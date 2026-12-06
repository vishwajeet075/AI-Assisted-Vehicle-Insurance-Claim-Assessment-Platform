import json
import logging
from typing import Any

_logger = logging.getLogger("app.workflow.trace")
_REDACTED_KEYS = {
    "claim_id",
    "customer_id",
    "policy_number",
    "registration",
    "vehicle_registration",
    "vin",
    "phone",
    "email",
    "customer_name",
    "garage_name",
    "incident_at",
    "description",
    "normalized_description",
    "vehicle_make",
    "vehicle_model",
    "vehicle_year",
    "evidence_id",
    "workflow_run_id",
    "thread_id",
    "policy_result",
    "claim_history",
    "estimate_extraction",
    "fraud_result",
    "anomaly_indicators",
    "reported_repair_amount",
    "reported_amount",
    "manual_reported_amount",
    "line_items",
    "line_total",
    "unit_amount",
    "coverage_limit",
    "deductible",
}
_REDACTED_CONTENT_KEYS = {
    "content",
    "messages",
    "prompt",
    "user_prompt",
    "system_prompt",
    "response_preview",
    "response_content",
    "summary",
    "coverage_summary",
    "message",
}


def trace_agent_event(
    *,
    enabled: bool,
    agent: str,
    model: str,
    event: str,
    payload: Any,
) -> None:
    if enabled:
        _logger.info(
            "AGENT_TRACE %s",
            json.dumps(
                {
                    "agent": agent,
                    "model": model,
                    "event": event,
                    "payload": _redact_payload(payload),
                },
                ensure_ascii=False,
                sort_keys=True,
                default=str,
            ),
        )


def _redact_payload(value: Any, *, key: str | None = None) -> Any:
    if key in _REDACTED_KEYS:
        return _redacted_metadata(value)
    if key in _REDACTED_CONTENT_KEYS:
        if key == "messages" and isinstance(value, list):
            return [
                {
                    "role": item.get("role"),
                    "content": _redacted_metadata(item.get("content")),
                }
                if isinstance(item, dict)
                else _redacted_metadata(item)
                for item in value
            ]
        return _redacted_metadata(value)
    if isinstance(value, dict):
        return {
            str(item_key): _redact_payload(item, key=str(item_key).lower())
            for item_key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact_payload(item) for item in value]
    return value


def _redacted_metadata(value: Any) -> dict[str, Any]:
    if isinstance(value, str):
        return {"redacted": True, "character_count": len(value)}
    if isinstance(value, (list, tuple)):
        return {"redacted": True, "item_count": len(value)}
    if isinstance(value, dict):
        return {"redacted": True, "field_count": len(value)}
    return {"redacted": True}


def provider_error_details(status_code: int, body: object) -> dict[str, object]:
    details: dict[str, object] = {"status_code": status_code}
    if isinstance(body, dict):
        error = body.get("error", body)
        if isinstance(error, dict):
            for key in ("type", "code", "param", "message"):
                value = error.get(key)
                if isinstance(value, str):
                    details[key] = value[:500]
    elif isinstance(body, str):
        details["message"] = body[:500]
    return details
