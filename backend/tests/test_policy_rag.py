import asyncio
import json
from types import SimpleNamespace

from langgraph.checkpoint.memory import MemorySaver
from pydantic import SecretStr

from app.workflow.agents import MockClaimAgents
from app.workflow.graph import build_claim_graph
from app.workflow.openai_investigator import OpenAICompatibleInvestigatorAgent
from app.workflow.policy_rag import (
    PolicyClauseRetriever,
    retrieve_policy_clauses_for_claim,
)
from app.workflow.schemas import ClaimWorkflowInput
from app.workflow.service import _build_assessment_summary


def test_policy_clause_retriever_ranks_domain_clauses() -> None:
    retriever = PolicyClauseRetriever()

    flood_clauses = retriever.retrieve(
        query="monsoon flood water ingress damaged radiator and intercooler",
        active_tags={"weather", "no_zero_dep"},
        top_k=3,
    )
    assert any(c["clause_id"] == "ADDON-ENG" for c in flood_clauses)

    ctl_clauses = retrieve_policy_clauses_for_claim(
        query="severe front damage estimate exceeds 75% IDV",
        coverage_type="comprehensive",
        zero_depreciation=False,
        constructive_total_loss_risk=True,
        has_consumables=True,
        top_k=4,
    )
    ids = [c["clause_id"] for c in ctl_clauses]
    assert "IMT-28" in ids
    assert "ADDON-CONS" in ids

    fraud_clauses = retrieve_policy_clauses_for_claim(
        query="recycled crash photo dhash mismatch",
        has_fraud_or_identity_signals=True,
        top_k=3,
    )
    assert any(c["clause_id"] == "GEN-COND-4" for c in fraud_clauses)


def test_graph_populates_cited_clauses_and_investigator_rag_tool() -> None:
    class FakeCompletions:
        def __init__(self) -> None:
            self.turn = 0

        async def create(self, **kwargs):
            self.turn += 1
            if self.turn == 1:
                tc = SimpleNamespace(
                    id="call_rag_1",
                    function=SimpleNamespace(
                        name="lookup_policy_wording_clauses",
                        arguments=json.dumps(
                            {"query": "constructive total loss 75% idv and consumables"}
                        ),
                    ),
                )
                msg = SimpleNamespace(content="", tool_calls=[tc])
                return SimpleNamespace(choices=[SimpleNamespace(message=msg)])

            payload = {
                "executive_brief": (
                    "Estimate triggers CTL threshold under IMT-28 and includes consumables."
                ),
                "key_findings": ["Repair estimate exceeds 75% of IDV (IMT-28 applies)."],
                "recommended_actions": ["Confirm CTL vs repair valuation before payout."],
            }
            msg = SimpleNamespace(content=json.dumps(payload), tool_calls=[])
            return SimpleNamespace(choices=[SimpleNamespace(message=msg)])

    fake_client = SimpleNamespace(
        chat=SimpleNamespace(completions=FakeCompletions()),
        close=lambda: asyncio.sleep(0),
    )
    investigator = OpenAICompatibleInvestigatorAgent(
        api_key=SecretStr("test-key"),
        base_url="https://example.invalid/v1",
        model="claude-sonnet-5",
        client=fake_client,
    )

    class CTLAgents(MockClaimAgents):
        async def policy_verification(self, state):
            return {
                "status": "succeeded",
                "eligible": True,
                "coverage_type": "comprehensive",
                "coverage_limit": 500_000.0,
                "deductible": 1_000.0,
                "insured_declared_value": 200_000.0,
                "zero_depreciation": False,
                "add_ons": [],
                "behavior_flags": [],
            }

        async def damage_assessment(self, state):
            return {
                "status": "succeeded",
                "damaged_parts": ["BUMPER"],
                "severity": "severe",
                "confidence": 0.94,
            }

    state = ClaimWorkflowInput(
        claim_id=202,
        customer_id=9,
        policy_number="POL-RAG-1",
        vehicle_make="Tata",
        vehicle_model="Nexon",
        vehicle_year=2022,
        vehicle_registration="MH12RG2022",
        incident_at="2026-12-10T10:00:00",
        description="Severe front collision damaging bumper and radiator",
        evidence_refs=[
            {"evidence_id": 1, "kind": "image"},
            {"evidence_id": 2, "kind": "garage_estimate"},
        ],
        reported_repair_amount=175_000.0,
    ).to_state("run-rag-202", "thread-rag-202")

    graph = build_claim_graph(CTLAgents(investigator_adapter=investigator), MemorySaver())
    result = asyncio.run(
        graph.ainvoke(state, config={"configurable": {"thread_id": "t-rag-202"}})
    )

    clauses = result["estimate_validation"]["cited_policy_clauses"]
    assert len(clauses) >= 1
    assert any(c["clause_id"] == "IMT-28" for c in clauses)

    trace = result["investigation_result"]["tool_trace"]
    assert len(trace) == 1
    assert trace[0]["tool"] == "lookup_policy_wording_clauses"
    assert "Retrieved" in trace[0]["observation"]

    summary = _build_assessment_summary(result)
    assert len(summary["estimate"]["cited_policy_clauses"]) >= 1


def test_hybrid_dense_bm25_rrf_rag_expanded_corpus_and_custom_embedder() -> None:
    retriever = PolicyClauseRetriever()
    assert retriever.retrieval_mode == "hybrid_dense_bm25_rrf"

    # Expanded IMT + Add-on corpus retrieval
    towing = retriever.retrieve(query="flatbed crane recovery after highway crash", top_k=3)
    assert any(c["clause_id"] == "ADDON-RSA" for c in towing)

    gst = retriever.retrieve(query="workshop invoice billing gstin tax exceeds 28%", top_k=3)
    assert any(c["clause_id"] == "GEN-COND-8" for c in gst)

    # Dense semantic subword match even when exact keyword is inflected/misspelled
    dense_match = retriever.retrieve(query="waterlogged rainwater ingress", top_k=3)
    assert any(c["clause_id"] == "ADDON-ENG" for c in dense_match)

    # Pluggable external dense embedding callable triggers semantic_match via RRF
    def fake_embed(txt: str) -> list[float]:
        low = txt.casefold()
        if any(tok in low for tok in ("transponder", "fob", "xyzcustom")):
            return [1.0, 0.0]
        return [0.0, 1.0]

    custom = PolicyClauseRetriever(embed_fn=fake_embed)
    res = custom.retrieve(query="xyzcustom", top_k=2)
    assert res[0]["clause_id"] == "ADDON-KEY"
    assert "semantic_match" in res[0]["matched_terms"]
