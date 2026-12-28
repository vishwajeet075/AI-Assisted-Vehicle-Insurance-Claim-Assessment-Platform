import asyncio
import json
import re
from typing import Literal

from openai import APIConnectionError, APIError, APIStatusError, APITimeoutError, AsyncOpenAI
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError, field_validator

from app.workflow.agents import AgentExecutionError
from app.workflow.model_output import unwrap_json_fence
from app.workflow.parts import canonical_part_key
from app.workflow.prompt_safety import wrap_untrusted_text
from app.workflow.state import ClaimState, FraudAnalysisResult
from app.workflow.tracing import provider_error_details, trace_agent_event

_REQUEST_TIMEOUT_SECONDS = 30
_OUTPUT_TOKEN_BUDGETS = (1200, 2200)

_SYSTEM_INSTRUCTION = """
Analyze the supplied claim facts only for cross-evidence inconsistencies. Do
not decide fraud, produce a numerical score, or recommend a route. Do not
repeat estimate variance, claim frequency, policy eligibility, or image
confidence as anomalies; those are scored deterministically. Return a JSON
object with anomaly_indicators and summary. anomaly_indicators must contain
only these exact codes: description_damage_mismatch,
document_damage_mismatch, incident_timeline_mismatch, other_evidence_mismatch.
Return an empty list when no supported cross-evidence inconsistency is present.
Every indicator must be grounded in supplied facts. Do not invent evidence.
Do not treat low-speed impact, a drivable vehicle, or no injuries as
contradicting a severe damage label. Damage severity is a visual estimate, not
proof of impact speed or injury. A description_damage_mismatch requires an
explicit statement denying damage to a part that the image assessment detects.
Do not flag document_damage_mismatch merely because a garage estimate contains
an extra part or component. An extra estimate item is a document-review question,
not evidence of fraud, unless the supplied facts explicitly contradict whether
that item was damaged or involved. When unsure, return no document anomaly.
Only flag a directional front/rear or left/right conflict as
description_damage_mismatch when damage.impact_zones is supplied and explicitly
contradicts the impact side reported in the description.
If vehicle_identity_conflicts (document_vehicle_conflict, vehicle_class_conflict,
or vehicle_registration_conflict), reused_evidence_matches,
perceptually_similar_evidence, or evidence_reconciliation.overall_authenticity in
("blocked_synthetic_or_duplicate", "suspicious_requires_verification") are
present, you MUST include other_evidence_mismatch in anomaly_indicators and
explain those exact conflicts in summary — never claim no cross-evidence
inconsistencies exist. Do NOT treat unverified_gallery_provenance or
photo_exif_stripped alone as an anomaly or other_evidence_mismatch; missing EXIF
on a gallery/messaging upload is routine review context, not a fraud anomaly.
Keep summary concise (2-4 sentences).
""".strip()


class _FraudAnalysisOutput(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    anomaly_indicators: list[
        Literal[
            "description_damage_mismatch",
            "document_damage_mismatch",
            "incident_timeline_mismatch",
            "other_evidence_mismatch",
        ]
    ] = Field(default_factory=list, max_length=8)
    summary: str = Field(min_length=10, max_length=2000)

    @field_validator("anomaly_indicators", mode="before")
    @classmethod
    def normalize_indicator_aliases(cls, value: object) -> object:
        if not isinstance(value, list):
            return value
        aliases = {
            "description and damage mismatch": "description_damage_mismatch",
            "damage description mismatch": "description_damage_mismatch",
            "damage does not match description": "description_damage_mismatch",
            "damage doesn't match description": "description_damage_mismatch",
            "damage inconsistent with description": "description_damage_mismatch",
            "document mismatch": "document_damage_mismatch",
            "estimate mismatch": "document_damage_mismatch",
            "estimate damage mismatch": "document_damage_mismatch",
            "document does not match damage": "document_damage_mismatch",
            "timeline mismatch": "incident_timeline_mismatch",
            "incident timing mismatch": "incident_timeline_mismatch",
            "incident date mismatch": "incident_timeline_mismatch",
            "other mismatch": "other_evidence_mismatch",
            "cross evidence mismatch": "other_evidence_mismatch",
            "evidence inconsistency": "other_evidence_mismatch",
        }
        normalized: list[object] = []
        for item in value:
            if isinstance(item, str):
                key = " ".join(item.casefold().replace("_", " ").replace("-", " ").split())
                if key in {"none", "no anomaly", "no anomalies", "no mismatch"}:
                    continue
                mapped = aliases.get(key, item.casefold().strip().replace(" ", "_"))
                if mapped not in normalized:
                    normalized.append(mapped)
        return normalized


def _parse_fraud_output(raw_content: str) -> _FraudAnalysisOutput:
    unwrapped = unwrap_json_fence(raw_content)
    try:
        data = json.loads(unwrapped)
    except json.JSONDecodeError:
        start = unwrapped.find("{")
        end = unwrapped.rfind("}")
        if start == -1 or end <= start:
            raise
        data = json.loads(unwrapped[start : end + 1])
    if isinstance(data, dict) and isinstance(data.get("summary"), str):
        data["summary"] = data["summary"].strip()[:2000]
    return _FraudAnalysisOutput.model_validate(data)


class OpenAICompatibleFraudAnalysisAgent:
    prompt_version = "fraud-analysis-v3"

    def __init__(
        self,
        *,
        api_key: SecretStr | None,
        base_url: str,
        model: str,
        trace_enabled: bool = False,
    ) -> None:
        self.model = model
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

    async def fraud_analysis(self, state: ClaimState) -> FraudAnalysisResult:
        if self._client is None:
            raise AgentExecutionError(
                "llm_api_key_missing",
                "The OpenAI-compatible platform API key is not configured.",
            )
        estimate = state.get("estimate_validation")
        if estimate is None or estimate["status"] != "succeeded":
            raise AgentExecutionError(
                "estimate_validation_unavailable",
                "Validated estimate facts are required for fraud-signal analysis.",
            )
        extraction = state.get("estimate_extraction") or {}
        line_items = extraction.get("line_items", [])
        repair_items = [
            {
                "category": item.get("category"),
                "part_key": item.get("normalized_part_key"),
            }
            for item in line_items
            if isinstance(item, dict)
        ][:50]
        model_input = {
            "incident_at": state.get("incident_at"),
            "incident_description": wrap_untrusted_text(
                "incident_description",
                str(
                    state.get("intake_result", {}).get(
                        "normalized_description",
                        state["description"],
                    )
                ),
            ),
            "insured_vehicle": {
                "make": state.get("vehicle_make"),
                "model": state.get("vehicle_model"),
                "year": state.get("vehicle_year"),
                "registration": state.get("vehicle_registration"),
            },
            "policy": {
                "eligible": state.get("policy_result", {}).get("eligible"),
                "behavior_flags": state.get("policy_result", {}).get("behavior_flags", []),
            },
            "damage": state.get("damage_result"),
            "garage_estimate_items": repair_items,
            "vehicle_identity_conflicts": {
                "document_vehicle_conflict": estimate.get("document_vehicle_conflict"),
                "vehicle_class_conflict": estimate.get("vehicle_class_conflict"),
                "vehicle_registration_conflict": estimate.get("vehicle_registration_conflict"),
            },
            "evidence_reconciliation": estimate.get("evidence_reconciliation"),
            "garage_verification": estimate.get("garage_verification"),
            "estimate_dates": {
                "estimate_date": extraction.get("estimate_date"),
                "document_incident_date": extraction.get("document_incident_date"),
                "timeline_conflicts": estimate.get("timeline_conflicts", []),
            },
            "image_estimate_comparison": {
                "estimate_parts_not_image_confirmed": estimate.get(
                    "estimate_parts_not_image_confirmed", []
                ),
                "image_parts_not_on_estimate": estimate.get("image_parts_not_on_estimate", []),
            },
            "claim_history": state.get("claim_history"),
        }
        messages = [
            {"role": "system", "content": _SYSTEM_INSTRUCTION},
            {
                "role": "user",
                "content": (
                    "Identify only supported cross-evidence inconsistencies in these facts:\n"
                    f"{json.dumps(model_input, ensure_ascii=False)}"
                ),
            },
        ]
        trace_agent_event(
            enabled=self._trace_enabled,
            agent="fraud_analysis",
            model=self.model,
            event="provider_request",
            payload={"messages": messages},
        )

        try:
            parsed: _FraudAnalysisOutput | None = None
            for attempt, max_tokens in enumerate(_OUTPUT_TOKEN_BUDGETS):
                response = await asyncio.wait_for(
                    self._client.chat.completions.create(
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
                if not isinstance(content, str) or not content.strip():
                    if attempt == 0:
                        trace_agent_event(
                            enabled=self._trace_enabled,
                            agent="fraud_analysis",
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
                        "The AI platform returned an empty fraud-analysis response.",
                        retryable=True,
                    )
                try:
                    parsed = _parse_fraud_output(content)
                    break
                except (ValidationError, json.JSONDecodeError) as error:
                    if attempt == 0:
                        trace_agent_event(
                            enabled=self._trace_enabled,
                            agent="fraud_analysis",
                            model=self.model,
                            event="self_repair_retry",
                            payload={
                                "attempt": attempt + 1,
                                "finish_reason": finish_reason,
                                "next_max_tokens": _OUTPUT_TOKEN_BUDGETS[1],
                            },
                        )
                        messages = [
                            *messages,
                            {"role": "assistant", "content": content[:600]},
                            {
                                "role": "user",
                                "content": (
                                    "Your previous response was invalid or truncated. Reply ONLY "
                                    "with a valid raw JSON object containing keys "
                                    '"anomaly_indicators" (array of allowed enum strings) and '
                                    '"summary" (2-4 concise sentences).'
                                ),
                            },
                        ]
                        continue
                    trace_agent_event(
                        enabled=self._trace_enabled,
                        agent="fraud_analysis",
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
                        "The AI platform returned fraud-analysis data that did not match "
                        "the required schema.",
                        retryable=finish_reason == "length",
                    ) from error
        except AgentExecutionError:
            raise
        except (APITimeoutError, TimeoutError) as error:
            raise AgentExecutionError(
                "llm_request_timeout",
                "The fraud-analysis request timed out.",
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
                agent="fraud_analysis",
                model=self.model,
                event="provider_error",
                payload=provider_error_details(error.status_code, error.body),
            )
            raise AgentExecutionError(
                "llm_provider_error",
                "The AI platform could not complete fraud-signal analysis.",
                retryable=error.status_code == 429 or error.status_code >= 500,
            ) from error
        except APIError as error:
            raise AgentExecutionError(
                "llm_provider_error",
                "The AI platform returned an error for fraud analysis.",
            ) from error

        if parsed is None:
            raise AgentExecutionError(
                "llm_invalid_output",
                "The AI platform did not return valid fraud-analysis data.",
            )

        indicators = parsed.anomaly_indicators
        summary = parsed.summary
        damage = state.get("damage_result") or {}
        if "description_damage_mismatch" in indicators and not (
            _explicitly_denies_assessed_damage(
                state["description"],
                damage.get("damaged_parts", []),
            )
            or _has_directional_impact_conflict(
                state["description"],
                damage.get("impact_zones"),
            )
        ):
            indicators = [
                indicator for indicator in indicators if indicator != "description_damage_mismatch"
            ]
            summary = (
                "A proposed description-damage mismatch was suppressed because "
                "the supplied description does not explicitly deny an assessed "
                "damaged part or contradict observed impact zones."
            )

        return {
            "status": "succeeded",
            "anomaly_indicators": indicators,
            "summary": summary,
        }

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.close()


def _explicitly_denies_assessed_damage(
    description: str,
    damaged_parts: list[str],
) -> bool:
    aliases = {
        "BUMPER": ("bumper",),
        "GRILLE": ("grille", "grill"),
        "HEADLIGHT": ("headlight", "headlamp", "head light"),
        "FOG_LAMP": ("fog lamp", "fog light"),
        "HOOD": ("hood", "bonnet"),
        "FENDER": ("fender", "wing"),
        "DOOR": ("door",),
        "SIDE_MIRROR": ("side mirror", "wing mirror"),
        "TAILLIGHT": ("tail light", "taillight", "rear light"),
        "WINDSHIELD": ("windshield", "windscreen"),
        "TRUNK": ("trunk", "boot"),
        "WHEEL": ("wheel",),
        "TIRE": ("tire", "tyre"),
    }
    normalized_description = " ".join(description.casefold().split())
    for damaged_part in damaged_parts:
        part_aliases = aliases.get(canonical_part_key(damaged_part), ())
        for alias in part_aliases:
            part = re.escape(alias)
            patterns = (
                rf"\bno\s+(?:visible\s+)?damage\s+(?:to|on)\s+(?:the\s+)?{part}\b",
                rf"\b{part}\s+(?:was|is|were|are)\s+(?:not|never|undamaged)\b",
                rf"\b(?:did\s+not|didn't)\s+(?:damage|hit)\s+(?:the\s+)?{part}\b",
            )
            if any(re.search(pattern, normalized_description) for pattern in patterns):
                return True
    return False


def _has_directional_impact_conflict(
    description: str,
    impact_zones: object,
) -> bool:
    if not isinstance(impact_zones, list) or not impact_zones:
        return False
    zones = {str(zone).casefold() for zone in impact_zones}
    normalized = " ".join(description.casefold().split())
    claims_front = bool(
        re.search(r"\bfront(?:al)?\s+(?:collision|impact|end|hit|crash)\b", normalized)
    )
    claims_rear = bool(
        re.search(r"\brear(?:\s*-?\s*end)?\s+(?:collision|impact|hit|crash)\b", normalized)
        or re.search(r"\bhit\s+(?:from\s+)?(?:the\s+)?rear\b", normalized)
    )
    if claims_front and not claims_rear and "front" not in zones and "rear" in zones:
        return True
    if claims_rear and not claims_front and "rear" not in zones and "front" in zones:
        return True
    return False
