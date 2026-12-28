import asyncio
import json
from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pypdfium2 as pdfium
from langgraph.checkpoint.memory import MemorySaver
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.auth.roles import Role
from app.auth.tokens import create_access_token
from app.core.config import get_settings
from app.db.base import Base
from app.db.models import Claim, Policy, SettlementResult, User, WorkflowRun
from app.db.session import get_db_session
from app.main import create_app
from app.workflow.agents import MockClaimAgents
from app.workflow.copilot import OpenAICompatibleCaseCopilot
from app.workflow.graph import build_claim_graph

TEST_JWT_SECRET = "test-secret-for-copilot-and-pdf-tests-only-123"


def test_settlement_pdf_and_case_copilot_endpoints(monkeypatch) -> None:
    monkeypatch.setenv("APP_JWT_SECRET", TEST_JWT_SECRET)
    get_settings.cache_clear()

    async def exercise() -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            sf = async_sessionmaker(engine, expire_on_commit=False)

            async with sf() as session:
                owner = User(email="owner@example.com", role=Role.CUSTOMER.value, is_active=True)
                stranger = User(
                    email="other@example.com", role=Role.CUSTOMER.value, is_active=True
                )
                officer = User(
                    email="officer@example.com", role=Role.CLAIMS_OFFICER.value, is_active=True
                )
                session.add_all([owner, stranger, officer])
                await session.flush()

                policy = Policy(
                    customer_id=owner.id,
                    policy_number="BAL-2026-PDF1",
                    vehicle_registration="MH14PD1111",
                    vehicle_make="Maruti Suzuki",
                    vehicle_model="Baleno",
                    vehicle_year=2021,
                    status="active",
                    coverage_type="comprehensive",
                    start_date=date(2026, 1, 1),
                    end_date=date(2026, 12, 31),
                    coverage_limit=Decimal("450000.00"),
                    deductible=Decimal("1500.00"),
                    zero_dep=False,
                    insurer_name="Claimwise Motor Assurance",
                )
                session.add(policy)
                await session.flush()

                claim = Claim(
                    customer_id=owner.id,
                    policy_id=policy.id,
                    claim_number="CLM-PDF-101",
                    status="approved",
                    description="Rear bumper damage",
                    reported_repair_amount=Decimal("28000.00"),
                )
                session.add(claim)
                await session.flush()

                run = WorkflowRun(
                    run_id="run-pdf-101",
                    claim_id=claim.id,
                    thread_id="t-pdf-101",
                    graph_version="demo-v2",
                    state_schema_version=5,
                    status="completed",
                    route="auto_approve",
                    fraud_score=12,
                    recommended_payout=Decimal("23500.00"),
                    assessment_summary={
                        "policy": {
                            "status": "succeeded",
                            "eligible": True,
                            "coverage_limit": 450000.0,
                            "deductible": 1500.0,
                            "zero_depreciation": False,
                        },
                        "estimate": {
                            "status": "succeeded",
                            "reported_amount": 28000.0,
                            "cited_policy_clauses": [
                                {"clause_id": "IMT-23", "title": "Material Depreciation"}
                            ],
                        },
                        "fraud": {"status": "succeeded", "score": 12},
                        "settlement": {
                            "status": "succeeded",
                            "parts_depreciation": 3000.0,
                            "zero_depreciation_applied": False,
                            "settlement_notes": "Applied catalog material-based depreciation.",
                        },
                    },
                )
                session.add(run)
                await session.flush()

                session.add(
                    SettlementResult(
                        workflow_run_id="run-pdf-101",
                        status="succeeded",
                        currency="INR",
                        reported_amount=Decimal("28000.00"),
                        approved_amount=Decimal("25000.00"),
                        coverage_limit=Decimal("450000.00"),
                        deductible=Decimal("1500.00"),
                        recommended_payout=Decimal("23500.00"),
                        rule_version="settlement-v2",
                    )
                )
                await session.commit()
                claim_id = claim.id
                owner_token = create_access_token(owner.id)
                stranger_token = create_access_token(stranger.id)
                officer_token = create_access_token(officer.id)

            class FakeCompletions:
                def __init__(self) -> None:
                    self.turn = 0

                async def create(self, **kwargs):
                    self.turn += 1
                    if self.turn == 1:
                        tc1 = SimpleNamespace(
                            id="call_sim",
                            function=SimpleNamespace(
                                name="simulate_settlement_override",
                                arguments=json.dumps({"override_repair_amount": 22000}),
                            ),
                        )
                        tc2 = SimpleNamespace(
                            id="call_rag",
                            function=SimpleNamespace(
                                name="lookup_policy_wording_clauses",
                                arguments=json.dumps({"query": "bumper plastic depreciation"}),
                            ),
                        )
                        msg = SimpleNamespace(content="", tool_calls=[tc1, tc2])
                        return SimpleNamespace(choices=[SimpleNamespace(message=msg)])

                    msg = SimpleNamespace(
                        content=json.dumps(
                            {
                                "answer": (
                                    "Adjusting repair basis to INR 22,000 yields net payout "
                                    "INR 20,500 after INR 1,500 deductible (IMT-23)."
                                ),
                                "cited_clauses": ["IMT-23"],
                                "suggested_override_amount": 22000.0,
                            }
                        ),
                        tool_calls=[],
                    )
                    return SimpleNamespace(choices=[SimpleNamespace(message=msg)])

            fake_client = SimpleNamespace(
                chat=SimpleNamespace(completions=FakeCompletions()),
                close=lambda: asyncio.sleep(0),
            )
            from pydantic import SecretStr

            copilot = OpenAICompatibleCaseCopilot(
                api_key=SecretStr("test-key"),
                base_url="https://example.invalid/v1",
                model="claude-sonnet-5",
                client=fake_client,
            )

            app = create_app()
            app.state.claim_graph = build_claim_graph(MockClaimAgents(), MemorySaver())
            app.state.case_copilot = copilot

            async def _db_override():
                async with sf() as s:
                    yield s

            app.dependency_overrides[get_db_session] = _db_override

            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                pdf_resp = await client.get(
                    f"/claims/{claim_id}/settlement/advice.pdf",
                    headers={"Authorization": f"Bearer {owner_token}"},
                )
                assert pdf_resp.status_code == 200
                assert pdf_resp.headers["content-type"] == "application/pdf"
                assert pdf_resp.content.startswith(b"%PDF-1.4")
                pdf_doc = pdfium.PdfDocument(pdf_resp.content)
                try:
                    extracted_text = "\n".join(
                        pdf_doc[i].get_textpage().get_text_range()
                        for i in range(len(pdf_doc))
                    )
                finally:
                    pdf_doc.close()
                assert "CLM-PDF-101" in extracted_text
                assert "23,500.00" in extracted_text
                assert "IMT-23" in extracted_text

                stranger_pdf = await client.get(
                    f"/claims/{claim_id}/settlement/advice.pdf",
                    headers={"Authorization": f"Bearer {stranger_token}"},
                )
                assert stranger_pdf.status_code == 404

                cust_copilot = await client.post(
                    f"/claims/{claim_id}/copilot",
                    json={"question": "What payout should I approve?"},
                    headers={"Authorization": f"Bearer {owner_token}"},
                )
                assert cust_copilot.status_code == 403

                staff_copilot = await client.post(
                    f"/claims/{claim_id}/copilot",
                    json={"question": "Simulate 22000 repair override"},
                    headers={"Authorization": f"Bearer {officer_token}"},
                )
                assert staff_copilot.status_code == 200
                body = staff_copilot.json()
                assert body["mode"] == "react"
                assert body["suggested_override_amount"] == 22000.0
                assert "IMT-23" in body["cited_clauses"]
                assert len(body["tool_trace"]) == 2
                assert body["tool_trace"][0]["tool"] == "simulate_settlement_override"

                # Follow-up turn carrying >1200-char assistant history and long question
                followup = await client.post(
                    f"/claims/{claim_id}/copilot",
                    json={
                        "question": "Re-check payout with GST and exclusions. " * 20,
                        "history": [
                            {"role": "user", "content": "Analyze end to end."},
                            {"role": "assistant", "content": "Detailed analysis. " * 150},
                        ],
                    },
                    headers={"Authorization": f"Bearer {officer_token}"},
                )
                assert followup.status_code == 200
        finally:
            await engine.dispose()

    asyncio.run(exercise())


def test_copilot_deterministic_fallback_without_api_key() -> None:
    copilot = OpenAICompatibleCaseCopilot(
        api_key=None,
        base_url="https://example.invalid/v1",
        model="claude-sonnet-5",
    )
    res = asyncio.run(
        copilot.answer_question(
            state={
                "claim_id": 5,
                "policy_result": {"eligible": True},
                "estimate_validation": {
                    "reported_amount": 18000.0,
                    "cited_policy_clauses": [{"clause_id": "IMT-23"}],
                    "estimate_parts_not_image_confirmed": ["BRACKET"],
                },
                "fraud_result": {"score": 25},
            },
            question="Summarize case discrepancies",
        )
    )
    assert res["mode"] == "deterministic_fallback"
    assert "IMT-23" in res["cited_clauses"]
    assert "BRACKET" in res["answer"]


def test_copilot_preserves_long_json_and_prose_answers_and_reconstructs_lines(
    monkeypatch,
) -> None:
    from app.workflow.copilot import reconstruct_claim_state_from_run

    long_answer = (
        "End-to-end claim assessment: Policy active & verified; Vehicle MH12NX4411 matched.\n"
        + ("- Line verification completed against catalog benchmarks and IMT-23.\n" * 35)
    )
    assert len(long_answer) > 1500

    class SequencedCompletions:
        def __init__(self, responses: list[object]) -> None:
            self._responses = list(responses)
            self.calls: list[dict] = []

        async def create(self, **kwargs):
            self.calls.append(kwargs)
            return self._responses.pop(0)

    tc_calc = SimpleNamespace(
        id="call_calc",
        function=SimpleNamespace(
            name="calculate_provisional_settlement",
            arguments=json.dumps({"override_repair_amount": 40296}),
        ),
    )
    long_json_seq = SequencedCompletions(
        [
            SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(content="", tool_calls=[tc_calc]),
                        finish_reason="tool_calls",
                    )
                ]
            ),
            SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content=json.dumps(
                                {
                                    "answer": long_answer,
                                    "cited_clauses": ["IMT-23", "ADDON-NILDEP"],
                                    "suggested_override_amount": None,
                                }
                            ),
                            tool_calls=[],
                        ),
                        finish_reason="stop",
                    )
                ]
            ),
        ]
    )

    class FakeClient:
        def __init__(self, completions) -> None:
            self.chat = SimpleNamespace(completions=completions)

        async def close(self) -> None:
            return None

    run_rec = SimpleNamespace(
        claim_id=12,
        customer_id=1,
        run_id="run-12",
        thread_id="t-12",
        graph_version="demo-v2",
        state_schema_version=5,
        status="review_required",
        route="manual_review",
        route_reasons=["Unverified gallery upload"],
        fraud_score=0,
        assessment_summary={
            "policy": {"eligible": True, "zero_dep": True, "deductible": 1000.0},
            "damage": {"damaged_parts": ["BUMPER", "HEADLIGHT"], "severity": "moderate"},
            "estimate": {"reported_amount": 40296.0, "cited_policy_clauses": []},
            "fraud": {"score": 0, "approval_eligibility": {"status": "review_required"}},
        },
    )
    claim_rec = SimpleNamespace(
        id=12,
        customer_id=1,
        claim_number="CLM-NEX-12",
        status="under_review",
        incident_at=datetime(2026, 12, 20, 10, 0),
        description="Front damage",
        reported_repair_amount=Decimal("40296.00"),
        policy=SimpleNamespace(
            policy_number="NEX-2026-1209-A1",
            vehicle_make="Tata",
            vehicle_model="Nexon",
            vehicle_year=2022,
            vehicle_registration="MH12NX4411",
        ),
    )
    extraction_rec = SimpleNamespace(
        garage_name="Pune Tata Workshop",
        currency="INR",
        line_items=[
            SimpleNamespace(
                line_number=1,
                description="Front Bumper Cover",
                category="part",
                normalized_part_key="BUMPER",
                quantity=Decimal("1"),
                unit_amount=Decimal("11500.00"),
                line_total=Decimal("11500.00"),
            )
        ],
    )
    market_rec = SimpleNamespace(
        expected_min=Decimal("33546.00"),
        expected_max=Decimal("50343.00"),
    )
    state = reconstruct_claim_state_from_run(
        claim_rec,
        run_rec,
        extraction_record=extraction_rec,
        market_record=market_rec,
    )
    assert len(state["estimate_extraction"]["line_items"]) == 1
    assert state["estimate_validation"]["expected_min"] == 33546.0

    monkeypatch.setattr(
        "app.workflow.copilot.AsyncOpenAI", lambda **kw: FakeClient(long_json_seq)
    )
    copilot = OpenAICompatibleCaseCopilot(
        api_key=SecretStr("test-key"),
        base_url="https://example.invalid/v1",
        model="claude-sonnet-5",
    )
    res_long = asyncio.run(
        copilot.answer_question(
            state=state,
            question="Explain payout and request clarification rules",
        )
    )
    assert res_long["mode"] == "react"
    assert len(res_long["answer"]) > 1500
    assert res_long["tool_trace"][0]["tool"] == "calculate_provisional_settlement"
    assert "39296.0" in res_long["tool_trace"][0]["observation"]
    # Verify extracted line items reached the LLM overview prompt
    assert "Front Bumper Cover" in long_json_seq.calls[0]["messages"][1]["content"]

    # Direct prose (non-JSON) response must also be kept cleanly instead of deterministic fallback
    prose_seq = SequencedCompletions(
        [
            SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content=(
                                "Approval cannot be authorized immediately because gallery "
                                "provenance requires officer review under IMT-23 and ADDON-NILDEP."
                            ),
                            tool_calls=[],
                        ),
                        finish_reason="stop",
                    )
                ]
            )
        ]
    )
    monkeypatch.setattr("app.workflow.copilot.AsyncOpenAI", lambda **kw: FakeClient(prose_seq))
    copilot_prose = OpenAICompatibleCaseCopilot(
        api_key=SecretStr("test-key"),
        base_url="https://example.invalid/v1",
        model="claude-sonnet-5",
    )
    res_prose = asyncio.run(
        copilot_prose.answer_question(
            state=state,
            question="Approve this claim immediately without review",
        )
    )
    assert res_prose["mode"] == "react"
    assert "cannot be authorized immediately" in res_prose["answer"]
    assert "IMT-23" in res_prose["cited_clauses"]
    assert "ADDON-NILDEP" in res_prose["cited_clauses"]
