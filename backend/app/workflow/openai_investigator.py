import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Any

from openai import APIConnectionError, APIError, APIStatusError, APITimeoutError, AsyncOpenAI
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError

from app.workflow.agents import AgentExecutionError
from app.workflow.model_output import unwrap_json_fence
from app.workflow.parts import canonical_part_key
from app.workflow.policy_rag import PolicyClauseRetriever
from app.workflow.repair_costs import RepairCostCatalog
from app.workflow.repair_knowledge_base import (
    _matching_references,
    expected_vehicle_class,
)
from app.workflow.state import (
    ClaimState,
    InvestigationResult,
    InvestigationToolTraceItem,
)
from app.workflow.tracing import provider_error_details, trace_agent_event

_REQUEST_TIMEOUT_SECONDS = 30
_MAX_REACT_STEPS = 4

_SYSTEM_INSTRUCTION = """
You are a senior motor insurance claims investigator running a bounded verification loop before a
claims officer makes the final decision.

Rules:
- Use your tools to inspect evidence integrity, estimate outliers, repair catalog benchmarks, and
  policy exclusions before concluding. Do not guess facts or invent claim IDs, prices, or dates.
- When you have enough evidence (within at most 3 tool rounds), reply ONLY with a raw JSON object:
  {
    "executive_brief": "2-3 concise sentences explaining the core risks and financial exposure.",
    "key_findings": ["specific grounded finding with exact numbers/parts/claims"],
    "recommended_actions": ["concrete next verification step for the claims officer"]
  }
- Keep key_findings <= 5 items and recommended_actions <= 4 items (each item <= 25 words). Do not
  recommend a fraud score change or make the final claim approval/rejection decision yourself.
""".strip()

_INVESTIGATION_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "inspect_evidence_integrity",
            "description": (
                "Inspect cross-claim duplicate hashes, visually similar crash photos (dHash), "
                "cross-account claims on the same registration plate, repeat part claims in 180 "
                "days, timeline mismatches, and vehicle/plate identity conflicts."
            ),
            "parameters": {
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "inspect_estimate_line_outliers",
            "description": (
                "Inspect garage estimate lines priced above or below catalog benchmarks, unpriced "
                "lines, GST/tax ratio validation, catalog coverage, and Constructive Total Loss "
                "ratio against policy Insured Declared Value."
            ),
            "parameters": {
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "inspect_policy_and_exclusions",
            "description": (
                "Inspect policy eligibility, coverage type, IDV, deductible, zero depreciation, "
                "add-ons (Consumables, Engine Protect), insurer clearance flags, and any triggered "
                "coverage exclusion warnings."
            ),
            "parameters": {
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "lookup_catalog_part_benchmark",
            "description": (
                "Look up the normalized repair catalog price range, price basis, and material "
                "depreciation category for a specific vehicle make, model, and part key."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "vehicle_make": {"type": "string"},
                    "vehicle_model": {"type": "string"},
                    "part_key": {"type": "string"},
                },
                "required": ["vehicle_make", "vehicle_model", "part_key"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "lookup_policy_wording_clauses",
            "description": (
                "Retrieve relevant Indian Motor Tariff (IMT) and standard motor insurance "
                "policy wording clauses (e.g., IMT-23 depreciation, IMT-28 CTL 75% IDV, "
                "ADDON-CONS consumables, ADDON-ENG hydro-lock, GEN-COND-4 fraud forfeiture)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                },
                "required": ["query"],
                "additionalProperties": False,
            },
        },
    },
]


class _InvestigationOutput(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    executive_brief: str = Field(min_length=10, max_length=1500)
    key_findings: list[str] = Field(min_length=1, max_length=5)
    recommended_actions: list[str] = Field(min_length=1, max_length=4)


def _parse_investigation_output(raw_content: str) -> _InvestigationOutput:
    unwrapped = unwrap_json_fence(raw_content)
    try:
        data = json.loads(unwrapped)
    except json.JSONDecodeError:
        start = unwrapped.find("{")
        end = unwrapped.rfind("}")
        if start == -1 or end <= start:
            raise
        data = json.loads(unwrapped[start : end + 1])
    if isinstance(data, dict):
        if isinstance(data.get("executive_brief"), str):
            data["executive_brief"] = data["executive_brief"].strip()[:1500]
        if isinstance(data.get("key_findings"), list):
            data["key_findings"] = [
                str(x).strip() for x in data["key_findings"] if str(x).strip()
            ][:5]
        if isinstance(data.get("recommended_actions"), list):
            data["recommended_actions"] = [
                str(x).strip() for x in data["recommended_actions"] if str(x).strip()
            ][:4]
    return _InvestigationOutput.model_validate(data)


def investigation_triggers(state: ClaimState) -> list[str]:
    """Return trigger codes explaining why a claim merits bounded ReAct investigation."""
    triggers: list[str] = []
    fraud = state.get("fraud_result") or {}
    score = fraud.get("score")
    if isinstance(score, int) and score >= 30:
        triggers.append("elevated_risk_score")

    fraud_analysis = state.get("fraud_analysis") or {}
    if fraud_analysis.get("anomaly_indicators"):
        triggers.append("cross_evidence_anomaly")

    policy = state.get("policy_result") or {}
    if policy.get("status") == "succeeded" and policy.get("eligible") is False:
        triggers.append("policy_ineligible")
    if policy.get("insurer_clearance_flags"):
        triggers.append("insurer_clearance_flag")

    estimate = state.get("estimate_validation") or {}
    if estimate.get("constructive_total_loss_risk"):
        triggers.append("constructive_total_loss_risk")
    if estimate.get("policy_exclusion_warnings"):
        triggers.append("policy_exclusion_warning")
    if (
        estimate.get("document_vehicle_conflict")
        or estimate.get("vehicle_class_conflict")
        or estimate.get("vehicle_registration_conflict")
    ):
        triggers.append("vehicle_identity_conflict")
    if estimate.get("timeline_conflicts"):
        triggers.append("timeline_conflict")
    tax_val = estimate.get("tax_validation") or {}
    if isinstance(tax_val, dict) and tax_val.get("status") == "excessive":
        triggers.append("excessive_tax")
    overrun = estimate.get("partial_reference_overrun")
    if isinstance(overrun, (int, float)) and overrun >= 50:
        triggers.append("partial_reference_overrun")

    history = state.get("claim_history") or {}
    if history.get("reused_evidence_matches"):
        triggers.append("duplicate_evidence_hash")
    if history.get("perceptually_similar_evidence"):
        triggers.append("similar_image_dhash")
    if history.get("cross_account_vehicle_claims"):
        triggers.append("cross_account_vehicle_claim")
    if history.get("same_incident_date_claims"):
        triggers.append("same_incident_date_claim")
    if int(history.get("prior_fraud_confirmed_count") or 0) > 0:
        triggers.append("prior_fraud_confirmed")
    forensics = history.get("evidence_forensics") or {}
    if isinstance(forensics, dict) and forensics.get("tamper_signals"):
        triggers.append("evidence_metadata_tampering")
    damage = state.get("damage_result") or {}
    if damage.get("photo_authenticity") in {"suspected_synthetic_or_ai", "screen_recapture"}:
        triggers.append("synthetic_or_spoofed_media")
    tamper_set = (
        set(forensics.get("tamper_signals") or []) if isinstance(forensics, dict) else set()
    )
    if tamper_set & {"c2pa_ai_provenance_detected", "spoofed_camera_exif_suspected"}:
        if "synthetic_or_spoofed_media" not in triggers:
            triggers.append("synthetic_or_spoofed_media")

    return triggers


class OpenAICompatibleInvestigatorAgent:
    """Bounded ReAct tool-calling investigator for anomalous or complex claims."""

    prompt_version = "claim-investigator-react-v1"

    def __init__(
        self,
        *,
        api_key: SecretStr | None,
        base_url: str,
        model: str,
        repair_cost_loader: Callable[[], Awaitable[RepairCostCatalog]] | None = None,
        trace_enabled: bool = False,
        max_steps: int = _MAX_REACT_STEPS,
        client: AsyncOpenAI | None = None,
    ) -> None:
        self.model = model
        self._repair_cost_loader = repair_cost_loader
        self._trace_enabled = trace_enabled
        self._max_steps = max(2, max_steps)
        self._client = (
            client
            if client is not None
            else (
                AsyncOpenAI(
                    api_key=api_key.get_secret_value(),
                    base_url=base_url,
                    timeout=_REQUEST_TIMEOUT_SECONDS,
                    max_retries=0,
                )
                if api_key is not None
                else None
            )
        )

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.close()

    async def investigate_anomalies(self, state: ClaimState) -> InvestigationResult:
        triggers = investigation_triggers(state)
        if not triggers:
            return {
                "status": "succeeded",
                "triggered_by": [],
                "executive_brief": "No investigation triggers fired; standard processing applies.",
                "key_findings": [],
                "recommended_actions": [],
                "tool_trace": [],
            }
        if self._client is None:
            raise AgentExecutionError(
                "llm_api_key_missing",
                "The OpenAI-compatible platform API key is not configured.",
            )

        case_overview = _compact_case_overview(state, triggers)
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": _SYSTEM_INSTRUCTION},
            {
                "role": "user",
                "content": (
                    "Investigate this flagged claim using tools and return your grounded brief:\n"
                    f"{json.dumps(case_overview, ensure_ascii=False)}"
                ),
            },
        ]
        tool_trace: list[InvestigationToolTraceItem] = []

        trace_agent_event(
            enabled=self._trace_enabled,
            agent="claim_investigator",
            model=self.model,
            event="provider_request",
            payload={"triggers": triggers, "max_steps": self._max_steps},
        )

        try:
            for step in range(1, self._max_steps + 1):
                is_final_step = step == self._max_steps
                kwargs: dict[str, Any] = {
                    "model": self.model,
                    "messages": messages,
                    "temperature": 0,
                    "max_tokens": 2200,
                }
                if not is_final_step:
                    kwargs["tools"] = _INVESTIGATION_TOOLS
                    kwargs["tool_choice"] = "auto"
                else:
                    kwargs["response_format"] = {"type": "json_object"}
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                "You have reached the investigation step limit. Provide your final "
                                "JSON object with executive_brief, key_findings, and "
                                "recommended_actions now."
                            ),
                        }
                    )

                response = await asyncio.wait_for(
                    self._client.chat.completions.create(**kwargs),
                    timeout=_REQUEST_TIMEOUT_SECONDS,
                )
                choice = response.choices[0] if response.choices else None
                message = choice.message if choice is not None else None
                if message is None:
                    raise ValueError("Empty investigator model response.")

                tool_calls = getattr(message, "tool_calls", None) or []
                if tool_calls and not is_final_step:
                    serialized_calls = [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.function.name,
                                "arguments": tc.function.arguments or "{}",
                            },
                        }
                        for tc in tool_calls
                    ]
                    messages.append(
                        {
                            "role": "assistant",
                            "content": message.content or "",
                            "tool_calls": serialized_calls,
                        }
                    )
                    for tc in tool_calls:
                        raw_args = tc.function.arguments or "{}"
                        observation_data = await self._execute_tool(
                            state=state,
                            name=tc.function.name,
                            raw_args=raw_args,
                        )
                        obs_summary = _summarize_observation(tc.function.name, observation_data)
                        tool_trace.append(
                            {
                                "step": step,
                                "tool": tc.function.name,
                                "observation": obs_summary,
                            }
                        )
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc.id,
                                "content": json.dumps(observation_data, ensure_ascii=False),
                            }
                        )
                    continue

                content = message.content if isinstance(message.content, str) else ""
                if not content.strip():
                    raise ValueError("Investigator returned empty final content.")
                try:
                    parsed = _parse_investigation_output(content)
                except (ValidationError, json.JSONDecodeError):
                    messages.append({"role": "assistant", "content": content[:600]})
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                "Your JSON was cut off or invalid. Reply ONLY with a shorter "
                                "valid JSON object containing executive_brief, "
                                "key_findings (<= 4 short items), "
                                "and recommended_actions (<= 3 short items)."
                            ),
                        }
                    )
                    retry_resp = await asyncio.wait_for(
                        self._client.chat.completions.create(
                            model=self.model,
                            messages=messages,
                            temperature=0,
                            max_tokens=2600,
                            response_format={"type": "json_object"},
                        ),
                        timeout=_REQUEST_TIMEOUT_SECONDS,
                    )
                    retry_choice = retry_resp.choices[0] if retry_resp.choices else None
                    retry_content = (
                        retry_choice.message.content
                        if retry_choice is not None and retry_choice.message is not None
                        else ""
                    )
                    if not isinstance(retry_content, str) or not retry_content.strip():
                        raise
                    parsed = _parse_investigation_output(retry_content)
                return {
                    "status": "succeeded",
                    "triggered_by": triggers,
                    "executive_brief": parsed.executive_brief,
                    "key_findings": list(parsed.key_findings),
                    "recommended_actions": list(parsed.recommended_actions),
                    "tool_trace": tool_trace,
                }
        except (
            APITimeoutError,
            APIConnectionError,
            APIStatusError,
            APIError,
            TimeoutError,
            ValidationError,
            ValueError,
            json.JSONDecodeError,
        ) as error:
            trace_agent_event(
                enabled=self._trace_enabled,
                agent="claim_investigator",
                model=self.model,
                event="investigator_fallback",
                payload=(
                    provider_error_details(error.status_code, error.body)
                    if isinstance(error, APIStatusError)
                    else {"error_type": type(error).__name__, "error": str(error)[:240]}
                ),
            )
            fallback = _deterministic_investigation_fallback(state, triggers, tool_trace)
            fallback["error"] = str(error)[:240]
            return fallback

        return _deterministic_investigation_fallback(state, triggers, tool_trace)

    async def _execute_tool(
        self,
        *,
        state: ClaimState,
        name: str,
        raw_args: str,
    ) -> dict[str, Any]:
        try:
            args = json.loads(raw_args) if raw_args.strip() else {}
        except json.JSONDecodeError:
            return {"error": f"Invalid JSON arguments for tool {name}."}
        if not isinstance(args, dict):
            return {"error": "Tool arguments must be a JSON object."}

        if name == "inspect_evidence_integrity":
            return _tool_inspect_evidence_integrity(state)
        if name == "inspect_estimate_line_outliers":
            return _tool_inspect_estimate_line_outliers(state)
        if name == "inspect_policy_and_exclusions":
            return _tool_inspect_policy_and_exclusions(state)
        if name == "lookup_catalog_part_benchmark":
            return await _tool_lookup_catalog_part_benchmark(
                loader=self._repair_cost_loader,
                state=state,
                vehicle_make=str(args.get("vehicle_make") or state.get("vehicle_make") or ""),
                vehicle_model=str(args.get("vehicle_model") or state.get("vehicle_model") or ""),
                part_key=str(args.get("part_key") or ""),
            )
        if name == "lookup_policy_wording_clauses":
            return _tool_lookup_policy_wording_clauses(state, str(args.get("query") or ""))
        return {"error": f"Unknown investigation tool: {name}"}


def _compact_case_overview(state: ClaimState, triggers: list[str]) -> dict[str, Any]:
    fraud = state.get("fraud_result") or {}
    estimate = state.get("estimate_validation") or {}
    policy = state.get("policy_result") or {}
    return {
        "claim_id": state.get("claim_id"),
        "vehicle": {
            "make": state.get("vehicle_make"),
            "model": state.get("vehicle_model"),
            "year": state.get("vehicle_year"),
            "registration": state.get("vehicle_registration"),
        },
        "incident_at": state.get("incident_at"),
        "description": state.get("description", "")[:350],
        "triggers": triggers,
        "fraud_score": fraud.get("score"),
        "fraud_category": fraud.get("category"),
        "evidence_risk_signals": fraud.get("evidence_risk_signals", []),
        "reported_amount": estimate.get("reported_amount"),
        "insured_declared_value": policy.get("insured_declared_value"),
    }


def _tool_inspect_evidence_integrity(state: ClaimState) -> dict[str, Any]:
    history = state.get("claim_history") or {}
    estimate = state.get("estimate_validation") or {}
    policy = state.get("policy_result") or {}
    damage = state.get("damage_result") or {}
    return {
        "reused_evidence_matches": history.get("reused_evidence_matches", []),
        "perceptually_similar_evidence": history.get("perceptually_similar_evidence", []),
        "cross_account_vehicle_claims": history.get("cross_account_vehicle_claims", []),
        "same_incident_date_claims": history.get("same_incident_date_claims", []),
        "prior_claimed_parts": history.get("prior_claimed_parts", [])[:10],
        "prior_fraud_confirmed_count": history.get("prior_fraud_confirmed_count", 0),
        "evidence_forensics": history.get("evidence_forensics"),
        "document_vehicle_conflict": estimate.get("document_vehicle_conflict"),
        "vehicle_class_conflict": estimate.get("vehicle_class_conflict"),
        "vehicle_registration_conflict": estimate.get("vehicle_registration_conflict"),
        "timeline_conflicts": estimate.get("timeline_conflicts", []),
        "insurer_clearance_flags": policy.get("insurer_clearance_flags", []),
        "image_confidence": damage.get("confidence"),
        "photo_authenticity": damage.get("photo_authenticity"),
        "authenticity_cues": damage.get("authenticity_cues", []),
        "garage_verification": estimate.get("garage_verification"),
        "estimate_parts_not_image_confirmed": estimate.get(
            "estimate_parts_not_image_confirmed", []
        ),
    }


def _tool_inspect_estimate_line_outliers(state: ClaimState) -> dict[str, Any]:
    estimate = state.get("estimate_validation") or {}
    policy = state.get("policy_result") or {}
    outliers = [
        line
        for line in (estimate.get("line_comparisons") or [])
        if isinstance(line, dict) and line.get("status") in {"above", "below", "unpriced"}
    ][:12]
    return {
        "comparison_status": estimate.get("comparison_status"),
        "reported_amount": estimate.get("reported_amount"),
        "expected_min": estimate.get("expected_min"),
        "expected_max": estimate.get("expected_max"),
        "variance_score": estimate.get("variance_score"),
        "evidence_coverage": estimate.get("evidence_coverage"),
        "constructive_total_loss_risk": estimate.get("constructive_total_loss_risk", False),
        "insured_declared_value": policy.get("insured_declared_value"),
        "tax_validation": estimate.get("tax_validation"),
        "outlier_lines": outliers,
        "uncovered_market_scopes": estimate.get("uncovered_market_scopes", []),
    }


def _tool_inspect_policy_and_exclusions(state: ClaimState) -> dict[str, Any]:
    policy = state.get("policy_result") or {}
    estimate = state.get("estimate_validation") or {}
    intake = state.get("intake_result") or {}
    return {
        "eligible": policy.get("eligible"),
        "verification_status": policy.get("verification_status"),
        "coverage_type": policy.get("coverage_type"),
        "coverage_limit": policy.get("coverage_limit"),
        "deductible": policy.get("deductible"),
        "insured_declared_value": policy.get("insured_declared_value"),
        "zero_depreciation": policy.get("zero_depreciation"),
        "add_ons": policy.get("add_ons", []),
        "insurer_reference_id": policy.get("insurer_reference_id"),
        "insurer_clearance_flags": policy.get("insurer_clearance_flags", []),
        "accident_type": intake.get("accident_type"),
        "flood_or_fire_risk": intake.get("flood_or_fire_risk", False),
        "policy_exclusion_warnings": estimate.get("policy_exclusion_warnings", []),
    }


async def _tool_lookup_catalog_part_benchmark(
    *,
    loader: Callable[[], Awaitable[RepairCostCatalog]] | None,
    state: ClaimState,
    vehicle_make: str,
    vehicle_model: str,
    part_key: str,
) -> dict[str, Any]:
    canonical = canonical_part_key(part_key) or part_key.strip().upper()
    if loader is None:
        return {
            "part_key": canonical,
            "status": "catalog_loader_unavailable",
            "expected_min": None,
            "expected_max": None,
        }
    catalog = await loader()
    vehicle_year = state.get("vehicle_year")
    year_int = vehicle_year if isinstance(vehicle_year, int) else 2022
    vclass = expected_vehicle_class(
        vehicle_make,
        vehicle_model,
        year=year_int,
        catalog=catalog,
    )
    matches = _matching_references(
        catalog.references,
        scope_type="part",
        scope_key=canonical,
        vehicle_class=vclass,
        vehicle_make=vehicle_make,
        vehicle_model=vehicle_model,
        vehicle_year=year_int,
    )
    taxonomy = catalog.taxonomy.get(canonical)
    material_cat = taxonomy.material_type if taxonomy is not None else None
    depreciation_rate = (
        float(taxonomy.default_depreciation_pct / 100) if taxonomy is not None else None
    )
    if not matches:
        flat_price = catalog.prices.get(canonical)
        if flat_price is not None:
            return {
                "part_key": canonical,
                "vehicle": f"{vehicle_make} {vehicle_model}".strip(),
                "status": "found",
                "expected_min": float(flat_price),
                "expected_max": float(flat_price),
                "price_basis": "catalog_default",
                "source_name": f"Catalog {catalog.version}",
                "material_category": material_cat,
                "depreciation_rate": depreciation_rate,
            }
        return {
            "part_key": canonical,
            "vehicle": f"{vehicle_make} {vehicle_model}".strip(),
            "status": "not_found_in_catalog",
            "material_category": material_cat,
            "depreciation_rate": depreciation_rate,
        }
    ref = matches[0]
    return {
        "part_key": canonical,
        "vehicle": f"{vehicle_make} {vehicle_model}".strip(),
        "status": "found",
        "expected_min": float(min(m.minimum_amount for m in matches)),
        "expected_max": float(max(m.maximum_amount for m in matches)),
        "price_basis": ref.price_basis,
        "source_name": ref.source_title,
        "material_category": material_cat,
        "depreciation_rate": depreciation_rate,
    }


def _tool_lookup_policy_wording_clauses(state: ClaimState, query: str) -> dict[str, Any]:
    policy = state.get("policy_result") or {}
    estimate = state.get("estimate_validation") or {}
    tags: set[str] = {"always"}
    if not policy.get("zero_depreciation"):
        tags.add("no_zero_dep")
    else:
        tags.add("zero_dep")
    if estimate.get("constructive_total_loss_risk"):
        tags.add("ctl")
    if estimate.get("policy_exclusion_warnings"):
        tags.add("consumables")
    clauses = PolicyClauseRetriever().retrieve(query=query, active_tags=tags, top_k=3)
    return {
        "query": query,
        "clauses": clauses,
    }


def _summarize_observation(tool_name: str, data: dict[str, Any]) -> str:
    if "error" in data:
        return str(data["error"])[:220]
    if tool_name == "inspect_evidence_integrity":
        counts = [
            f"dup_hash={len(data.get('reused_evidence_matches') or [])}",
            f"dhash={len(data.get('perceptually_similar_evidence') or [])}",
            f"cross_acct={len(data.get('cross_account_vehicle_claims') or [])}",
            f"repeat_parts={len(data.get('prior_claimed_parts') or [])}",
            f"timeline={len(data.get('timeline_conflicts') or [])}",
        ]
        return "Evidence check: " + ", ".join(counts)
    if tool_name == "inspect_estimate_line_outliers":
        outliers = len(data.get("outlier_lines") or [])
        ctl = bool(data.get("constructive_total_loss_risk"))
        tax_status = (data.get("tax_validation") or {}).get("status", "unknown")
        return f"Outliers={outliers}, CTL_risk={ctl}, tax={tax_status}"
    if tool_name == "inspect_policy_and_exclusions":
        exclusions = len(data.get("policy_exclusion_warnings") or [])
        flags = len(data.get("insurer_clearance_flags") or [])
        return (
            f"Eligible={data.get('eligible')}, zero_dep={data.get('zero_depreciation')}, "
            f"exclusions={exclusions}, clearance_flags={flags}"
        )
    if tool_name == "lookup_catalog_part_benchmark":
        part = data.get("part_key")
        if data.get("status") == "found":
            return (
                f"{part}: INR {data.get('expected_min')}-{data.get('expected_max')} "
                f"({data.get('price_basis')})"
            )
        return f"{part}: {data.get('status')}"
    if tool_name == "lookup_policy_wording_clauses":
        clauses = data.get("clauses") or []
        ids = ", ".join(str(c.get("clause_id")) for c in clauses if isinstance(c, dict))
        return f"Retrieved {len(clauses)} clause(s): {ids or 'none'}"
    return json.dumps(data, ensure_ascii=False)[:220]


def _deterministic_investigation_fallback(
    state: ClaimState,
    triggers: list[str],
    tool_trace: list[InvestigationToolTraceItem],
) -> InvestigationResult:
    fraud = state.get("fraud_result") or {}
    signals = list(fraud.get("evidence_risk_signals") or [])
    findings = [
        f"Risk signal detected: {sig.replace('_', ' ')}."
        for sig in signals[:4]
    ]
    estimate = state.get("estimate_validation") or {}
    if estimate.get("constructive_total_loss_risk"):
        findings.append("Reported repair estimate is at least 75% of Insured Declared Value.")
    for warning in (estimate.get("policy_exclusion_warnings") or [])[:2]:
        findings.append(str(warning))
    if not findings:
        findings = [f"Investigation triggered by {', '.join(triggers)}."]

    return {
        "status": "degraded",
        "triggered_by": triggers,
        "executive_brief": (
            "Claim triggered automated escalation checks ("
            + ", ".join(t.replace("_", " ") for t in triggers[:3])
            + "). Claims-officer verification of highlighted signals is required."
        ),
        "key_findings": findings[:5],
        "recommended_actions": [
            "Verify flagged evidence, vehicle identity, and policy exclusions before approval."
        ],
        "tool_trace": tool_trace,
    }
