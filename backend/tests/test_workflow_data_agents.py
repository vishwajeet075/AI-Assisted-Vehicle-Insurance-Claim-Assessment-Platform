import asyncio
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from app.workflow.agents import AgentExecutionError
from app.workflow.claim_history import DatabaseClaimHistoryAgent
from app.workflow.repair_costs import RepairCostCatalogLoader


class _SessionContext:
    async def __aenter__(self):
        return object()

    async def __aexit__(self, exc_type, exc, traceback):
        return None


class _SessionFactory:
    def __call__(self):
        return _SessionContext()


def _state() -> dict:
    return {
        "claim_id": 41,
        "customer_id": 7,
        "workflow_run_id": "run-41",
        "thread_id": "thread-41",
        "graph_version": "demo-v1",
        "state_schema_version": 1,
        "policy_number": "POL001",
        "incident_at": None,
        "description": "A collision damaged the bumper.",
        "evidence_refs": [],
        "reported_repair_amount": 15_000.0,
        "errors": [],
    }


def test_claim_history_counts_customer_scoped_rows(monkeypatch) -> None:
    async def count_for_customer(customer_id, *, current_claim_id):
        assert customer_id == 7
        assert current_claim_id == 41
        return 2

    async def count_fraud_confirmed_for_customer(customer_id, *, current_claim_id):
        assert customer_id == 7
        assert current_claim_id == 41
        return 1

    async def find_reused_evidence_matches(claim_id):
        assert claim_id == 41
        return [{"claim_id": 12, "claim_number": "CLM-12", "kind": "image"}]

    monkeypatch.setattr(
        "app.workflow.claim_history.ClaimHistoryRepository",
        lambda session: SimpleNamespace(
            count_for_customer=count_for_customer,
            count_fraud_confirmed_for_customer=count_fraud_confirmed_for_customer,
        ),
    )
    monkeypatch.setattr(
        "app.workflow.claim_history.EvidenceRepository",
        lambda session: SimpleNamespace(
            find_reused_evidence_matches=find_reused_evidence_matches,
        ),
    )
    agent = DatabaseClaimHistoryAgent(_SessionFactory())

    result = asyncio.run(agent.claim_history(_state()))

    assert result == {
        "status": "succeeded",
        "prior_claim_count": 2,
        "prior_fraud_confirmed_count": 1,
        "reused_evidence_matches": [{"claim_id": 12, "claim_number": "CLM-12", "kind": "image"}],
    }

    async def summarize_policy_context(customer_id, *, current_claim_id, incident_at):
        assert customer_id == 7
        assert current_claim_id == 41
        return (
            1,
            [{"claim_id": 40, "claim_number": "CLM-40", "status": "under_review"}],
            [],
        )

    monkeypatch.setattr(
        "app.workflow.claim_history.ClaimHistoryRepository",
        lambda session: SimpleNamespace(
            count_for_customer=count_for_customer,
            count_fraud_confirmed_for_customer=count_fraud_confirmed_for_customer,
            summarize_policy_context=summarize_policy_context,
        ),
    )
    enriched = asyncio.run(agent.claim_history(_state()))
    assert enriched["same_policy_prior_claim_count"] == 1
    assert enriched["other_vehicles_prior_claim_count"] == 1
    assert enriched["same_policy_open_claims"] == [
        {"claim_id": 40, "claim_number": "CLM-40", "status": "under_review"}
    ]
    assert enriched["same_incident_date_claims"] == []


def test_repair_cost_loader_returns_provenance_backed_ranges(monkeypatch) -> None:
    records = [
        SimpleNamespace(
            reference_key="part:bump:tata:nexon:2022:oem",
            scope_type="part",
            scope_key="BUMPER",
            make="Tata",
            model="Nexon",
            model_year=2022,
            vehicle_class=None,
            price_basis="oem",
            minimum_amount=Decimal("15000.00"),
            maximum_amount=Decimal("18000.00"),
            currency="INR",
            region="IN",
            unit="each",
            source_title="Source listing",
            source_url="https://example.test/bumper",
            source_observed_at=date(2026, 1, 1),
            reference_origin="public_source",
            fixture_version="seed-v1",
        ),
    ]

    async def list_active():
        return records

    monkeypatch.setattr(
        "app.workflow.repair_costs.RepairPriceReferenceRepository",
        lambda session: SimpleNamespace(list_active=list_active),
    )
    loader = RepairCostCatalogLoader(_SessionFactory())

    result = asyncio.run(loader.load())

    assert result.version == "seed-v1"
    assert result.prices == {}
    assert result.references[0].scope_key == "BUMPER"
    assert result.references[0].maximum_amount == Decimal("18000.00")
    assert result.references[0].source_url == "https://example.test/bumper"


def test_repair_cost_loader_rejects_mixed_currency(monkeypatch) -> None:
    async def list_active():
        return [
            SimpleNamespace(
                reference_key="part:bumper",
                scope_type="part",
                scope_key="BUMPER",
                make="Tata",
                model="Nexon",
                model_year=2022,
                vehicle_class=None,
                price_basis="oem",
                minimum_amount=Decimal("15000.00"),
                maximum_amount=Decimal("15000.00"),
                currency="INR",
                region="IN",
                unit="each",
                source_title="Source listing",
                source_url="https://example.test/bumper",
                source_observed_at=date(2026, 1, 1),
                reference_origin="public_source",
                fixture_version="seed-v1",
            ),
            SimpleNamespace(
                reference_key="part:door",
                scope_type="part",
                scope_key="DOOR",
                make="Tata",
                model="Nexon",
                model_year=2022,
                vehicle_class=None,
                price_basis="oem",
                minimum_amount=Decimal("25000.00"),
                maximum_amount=Decimal("25000.00"),
                currency="USD",
                region="US",
                unit="each",
                source_title="Source listing",
                source_url="https://example.test/door",
                source_observed_at=date(2026, 1, 1),
                reference_origin="public_source",
                fixture_version="seed-v1",
            ),
        ]

    monkeypatch.setattr(
        "app.workflow.repair_costs.RepairPriceReferenceRepository",
        lambda session: SimpleNamespace(list_active=list_active),
    )

    try:
        asyncio.run(RepairCostCatalogLoader(_SessionFactory()).load())
    except AgentExecutionError as error:
        assert error.code == "repair_cost_catalog_invalid"
    else:
        raise AssertionError("Mixed-currency reference data must fail explicitly.")


def test_repair_cost_loader_rejects_non_positive_price(monkeypatch) -> None:
    async def list_active():
        return [
            SimpleNamespace(
                reference_key="part:bumper",
                scope_type="part",
                scope_key="BUMPER",
                make="Tata",
                model="Nexon",
                model_year=2022,
                vehicle_class=None,
                price_basis="oem",
                minimum_amount=Decimal("0.00"),
                maximum_amount=Decimal("0.00"),
                currency="INR",
                region="IN",
                unit="each",
                source_title="Source listing",
                source_url="http://example.test/bumper",
                source_observed_at=date(2026, 1, 1),
                reference_origin="public_source",
                fixture_version="seed-v1",
            )
        ]

    monkeypatch.setattr(
        "app.workflow.repair_costs.RepairPriceReferenceRepository",
        lambda session: SimpleNamespace(list_active=list_active),
    )

    try:
        asyncio.run(RepairCostCatalogLoader(_SessionFactory()).load())
    except AgentExecutionError as error:
        assert error.code == "repair_cost_catalog_invalid"
    else:
        raise AssertionError("Non-positive repair prices must fail explicitly.")
