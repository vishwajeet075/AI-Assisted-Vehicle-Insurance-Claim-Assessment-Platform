import json
import logging

from app.workflow.tracing import trace_agent_event


def test_agent_trace_redacts_claim_details_and_model_content(caplog) -> None:
    caplog.set_level(logging.INFO, logger="app.workflow.trace")

    trace_agent_event(
        enabled=True,
        agent="claim_intake",
        model="test-model",
        event="provider_request",
        payload={
            "claim_id": 41,
            "customer_id": 7,
            "policy_number": "POLICY-SECRET",
            "vehicle_registration": "MH14CD5678",
            "messages": [
                {"role": "user", "content": "Private accident description"},
            ],
            "prompt": "Private prompt text",
        },
    )

    trace = json.loads(caplog.records[0].message.removeprefix("AGENT_TRACE "))
    serialized = json.dumps(trace)
    assert "POLICY-SECRET" not in serialized
    assert "MH14CD5678" not in serialized
    assert "Private accident description" not in serialized
    assert "Private prompt text" not in serialized
    assert trace["payload"]["messages"][0]["role"] == "user"
    assert trace["payload"]["messages"][0]["content"]["character_count"] == len(
        "Private accident description"
    )
