import asyncio
import json
from collections.abc import Awaitable, Callable

from openai import APIConnectionError, APIError, APIStatusError, APITimeoutError, AsyncOpenAI
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError

from app.workflow.agents import AgentExecutionError
from app.workflow.model_output import unwrap_json_fence
from app.workflow.policy_facts import PolicyFacts
from app.workflow.state import ClaimState, PolicyResult
from app.workflow.tracing import provider_error_details, trace_agent_event

_REQUEST_TIMEOUT_SECONDS = 30
_OUTPUT_TOKEN_BUDGETS = (512, 1024)
PolicyFactsLoader = Callable[[ClaimState], Awaitable[PolicyFacts]]

_SYSTEM_INSTRUCTION = """
Explain the supplied policy facts concisely for a vehicle insurance claim review.
If verification_status is independently_verified, describe the policy as
verified with the issuing insurer; if customer_confirmed, describe it neutrally
as customer-confirmed policy details without claiming insurer verification. Do
not mention demo or test mode. Do not invent coverage, endorsements, exclusions,
or conditions. Do not decide policy eligibility, claim acceptance, fault, fraud,
or payout; deterministic application rules perform eligibility checks. Return
only a JSON object with one field, coverage_summary, containing a concise factual
explanation (under 500 characters, 2-3 sentences) grounded only in the supplied
policy details, with no Markdown fences. If a fact is missing, say it is
unavailable.
""".strip()


class _PolicyInterpretationOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    coverage_summary: str = Field(min_length=10, max_length=1000)


class OpenAICompatiblePolicyInterpretationAgent:
    prompt_version = "policy-interpretation-v1"

    def __init__(
        self,
        *,
        api_key: SecretStr | None,
        base_url: str,
        model: str,
        policy_loader: PolicyFactsLoader,
        trace_enabled: bool = False,
    ) -> None:
        self.model = model
        self._policy_loader = policy_loader
        self._trace_enabled = trace_enabled
        self._client = (
            AsyncOpenAI(
                api_key=api_key.get_secret_value(),
                base_url=base_url,
                timeout=_REQUEST_TIMEOUT_SECONDS,
                max_retries=0,
            )
            if api_key is not None
            else None
        )

    async def policy_verification(self, state: ClaimState) -> PolicyResult:
        facts = await self._policy_loader(state)
        eligible, behavior_flags = facts.eligibility
        summary_error: AgentExecutionError | None = None
        try:
            client = self._client
            if client is None:
                raise AgentExecutionError(
                    "llm_api_key_missing",
                    "The OpenAI-compatible platform API key is not configured.",
                )
            coverage_summary = await self._request_coverage_summary(facts, client)
        except AgentExecutionError as error:
            summary_error = error
            coverage_summary = _fallback_coverage_summary(facts)
            trace_agent_event(
                enabled=self._trace_enabled,
                agent="policy_interpretation",
                model=self.model,
                event="summary_fallback",
                payload={"error_code": error.code},
            )

        result: PolicyResult = {
            "status": "succeeded",
            "eligible": eligible,
            "verification_status": facts.verification_status,
            "coverage_type": facts.coverage_type,
            "coverage_limit": float(facts.coverage_limit),
            "deductible": float(facts.deductible),
            "behavior_flags": behavior_flags,
            "zero_depreciation": facts.zero_depreciation,
            "coverage_summary": coverage_summary,
            "summary_status": "fallback" if summary_error else "succeeded",
        }
        if facts.insured_declared_value is not None:
            result["insured_declared_value"] = float(facts.insured_declared_value)
        if facts.add_ons:
            result["add_ons"] = list(facts.add_ons)
        if facts.insurer_flags:
            result["insurer_clearance_flags"] = list(facts.insurer_flags)
        if facts.insurer_reference_id:
            result["insurer_reference_id"] = facts.insurer_reference_id
        if summary_error is not None:
            result["summary_warning"] = (
                "AI policy explanation unavailable; this summary uses stored policy facts."
            )
            result["summary_error"] = summary_error.code
        return result

    async def _request_coverage_summary(
        self, facts: PolicyFacts, client: AsyncOpenAI
    ) -> str:
        model_facts = facts.to_model_input()
        messages = [
            {"role": "system", "content": _SYSTEM_INSTRUCTION},
            {
                "role": "user",
                "content": (
                    "Summarize these supplied policy facts. Do not change them:\n"
                    f"{json.dumps(model_facts, ensure_ascii=False)}"
                ),
            },
        ]
        trace_agent_event(
            enabled=self._trace_enabled,
            agent="policy_interpretation",
            model=self.model,
            event="provider_request",
            payload={
                "messages": messages,
                "deterministic_eligibility": facts.eligibility[0],
            },
        )

        try:
            parsed: _PolicyInterpretationOutput | None = None
            for attempt, max_tokens in enumerate(_OUTPUT_TOKEN_BUDGETS):
                response = await asyncio.wait_for(
                    client.chat.completions.create(
                        model=self.model,
                        messages=messages,
                        response_format={"type": "json_object"},
                        temperature=0,
                        max_tokens=max_tokens,
                    ),
                    timeout=_REQUEST_TIMEOUT_SECONDS,
                )
                choice = response.choices[0] if response.choices else None
                content = choice.message.content if choice is not None else None
                finish_reason = (
                    getattr(choice, "finish_reason", None) if choice is not None else None
                )
                if not isinstance(content, str) or not content:
                    if finish_reason == "length" and attempt == 0:
                        trace_agent_event(
                            enabled=self._trace_enabled,
                            agent="policy_interpretation",
                            model=self.model,
                            event="truncated_response_retry",
                            payload={
                                "attempt": attempt + 1,
                                "next_max_tokens": _OUTPUT_TOKEN_BUDGETS[1],
                            },
                        )
                        continue
                    raise AgentExecutionError(
                        "llm_output_truncated"
                        if finish_reason == "length"
                        else "llm_empty_response",
                        "The AI platform returned an empty policy-interpretation response.",
                        retryable=True,
                    )
                try:
                    parsed = _PolicyInterpretationOutput.model_validate_json(
                        unwrap_json_fence(content)
                    )
                    break
                except ValidationError as error:
                    if finish_reason == "length" and attempt == 0:
                        trace_agent_event(
                            enabled=self._trace_enabled,
                            agent="policy_interpretation",
                            model=self.model,
                            event="truncated_response_retry",
                            payload={
                                "attempt": attempt + 1,
                                "next_max_tokens": _OUTPUT_TOKEN_BUDGETS[1],
                            },
                        )
                        continue
                    trace_agent_event(
                        enabled=self._trace_enabled,
                        agent="policy_interpretation",
                        model=self.model,
                        event="provider_invalid_output",
                        payload={
                            "response_preview": content[:300],
                            "response_truncated": len(content) > 300,
                            "finish_reason": finish_reason,
                            "content_length": len(content),
                            "attempt_number": attempt + 1,
                            "max_tokens": max_tokens,
                            "validation_errors": [
                                {
                                    "location": item["loc"],
                                    "type": item["type"],
                                    "message": item["msg"],
                                }
                                for item in error.errors(include_input=False)
                            ],
                        },
                    )
                    raise AgentExecutionError(
                        "llm_output_truncated"
                        if finish_reason == "length"
                        else "llm_invalid_output",
                        "The AI platform returned policy interpretation that did not match "
                        "the required schema.",
                        retryable=finish_reason == "length",
                    ) from error
        except (APITimeoutError, TimeoutError) as error:
            raise AgentExecutionError(
                "llm_request_timeout",
                "The policy-interpretation request timed out.",
                retryable=True,
            ) from error
        except APIConnectionError as error:
            raise AgentExecutionError(
                "llm_connection_error",
                "The OpenAI-compatible AI platform could not be reached.",
                retryable=True,
            ) from error
        except APIStatusError as error:
            trace_agent_event(
                enabled=self._trace_enabled,
                agent="policy_interpretation",
                model=self.model,
                event="provider_error",
                payload=provider_error_details(error.status_code, error.body),
            )
            raise AgentExecutionError(
                "llm_provider_error",
                "The AI platform could not complete policy interpretation.",
                retryable=error.status_code == 429 or error.status_code >= 500,
            ) from error
        except APIError as error:
            raise AgentExecutionError(
                "llm_provider_error",
                "The AI platform returned an error for policy interpretation.",
            ) from error

        if parsed is None:
            raise AgentExecutionError(
                "llm_invalid_output",
                "The AI platform did not return valid policy-interpretation data.",
            )

        return parsed.coverage_summary

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.close()


def _fallback_coverage_summary(facts: PolicyFacts) -> str:
    incident_date = facts.incident_date.isoformat() if facts.incident_date else "unavailable"
    verification_status = facts.verification_status or "unavailable"
    zero_depreciation = "included" if facts.zero_depreciation else "not listed"
    return (
        f"Supplied policy record: status {facts.policy_status}; coverage type "
        f"{facts.coverage_type}; policy period {facts.start_date.isoformat()} through "
        f"{facts.end_date.isoformat()}; incident date {incident_date}; coverage limit "
        f"INR {facts.coverage_limit}; deductible INR {facts.deductible}; "
        f"zero-depreciation add-on {zero_depreciation}; verification status "
        f"{verification_status}."
    )
