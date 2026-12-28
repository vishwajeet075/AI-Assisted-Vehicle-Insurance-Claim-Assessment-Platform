import asyncio
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO

from langgraph.checkpoint.memory import MemorySaver
from PIL import Image, ImageDraw
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.auth.roles import Role
from app.db.base import Base
from app.db.models import (
    Claim,
    ClaimImage,
    EstimateExtraction,
    EstimateExtractionItem,
    Policy,
    User,
    WorkflowRun,
)
from app.evidence.perceptual import compute_image_dhash, dhash_hamming_distance
from app.repositories.claims import ClaimHistoryRepository, EvidenceRepository
from app.workflow.agents import MockClaimAgents
from app.workflow.graph import build_claim_graph
from app.workflow.repair_costs import RepairCostCatalog, RepairPriceReference, RepairTaxonomyEntry
from app.workflow.schemas import ClaimWorkflowInput


def _make_sample_image_bytes(
    fmt: str = "PNG", resize_to: tuple[int, int] | None = None
) -> bytes:
    img = Image.new("RGB", (240, 160), color=(30, 80, 140))
    draw = ImageDraw.Draw(img)
    draw.rectangle([20, 20, 110, 90], fill=(220, 60, 40))
    draw.ellipse([120, 30, 180, 100], fill=(240, 200, 40))
    if resize_to is not None:
        img = img.resize(resize_to, Image.Resampling.LANCZOS)
    buf = BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


def test_perceptual_hash_catches_recompressed_or_resized_image() -> None:
    png_bytes = _make_sample_image_bytes("PNG")
    resized_jpg_bytes = _make_sample_image_bytes("JPEG", resize_to=(180, 120))

    h1 = compute_image_dhash(png_bytes)
    h2 = compute_image_dhash(resized_jpg_bytes)

    assert h1 is not None and h2 is not None
    assert len(h1) == 16
    assert dhash_hamming_distance(h1, h2) <= 4


def test_cross_account_perceptual_and_repeat_part_repositories() -> None:
    async def exercise() -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            sf = async_sessionmaker(engine, expire_on_commit=False)

            png_bytes = _make_sample_image_bytes("PNG")
            jpg_bytes = _make_sample_image_bytes("JPEG", resize_to=(180, 120))
            h1 = compute_image_dhash(png_bytes)
            h2 = compute_image_dhash(jpg_bytes)

            async with sf() as session:
                u1 = User(email="owner1@example.com", role=Role.CUSTOMER.value, is_active=True)
                u2 = User(email="owner2@example.com", role=Role.CUSTOMER.value, is_active=True)
                session.add_all([u1, u2])
                await session.flush()

                p1 = Policy(
                    customer_id=u1.id,
                    policy_number="P-A1",
                    vehicle_registration="MH14PQ5544",
                    vehicle_make="Maruti Suzuki",
                    vehicle_model="Baleno",
                    vehicle_year=2021,
                    status="active",
                    coverage_type="comprehensive",
                    start_date=date(2026, 1, 1),
                    end_date=date(2026, 12, 31),
                    coverage_limit=Decimal("450000"),
                    deductible=Decimal("1500"),
                    zero_dep=False,
                )
                p2 = Policy(
                    customer_id=u2.id,
                    policy_number="P-A2",
                    vehicle_registration="MH14PQ5544",
                    vehicle_make="Maruti Suzuki",
                    vehicle_model="Baleno",
                    vehicle_year=2021,
                    status="active",
                    coverage_type="comprehensive",
                    start_date=date(2026, 1, 1),
                    end_date=date(2026, 12, 31),
                    coverage_limit=Decimal("450000"),
                    deductible=Decimal("1500"),
                    zero_dep=False,
                )
                session.add_all([p1, p2])
                await session.flush()

                c1 = Claim(
                    customer_id=u1.id,
                    policy_id=p1.id,
                    claim_number="CLM-PRIOR-1",
                    status="approved",
                    incident_at=datetime(2026, 11, 1, 10, 0, 0),
                    description="Rear bumper hit",
                )
                c2 = Claim(
                    customer_id=u2.id,
                    policy_id=p2.id,
                    claim_number="CLM-CUR-2",
                    status="processing",
                    incident_at=datetime(2026, 12, 10, 10, 0, 0),
                    description="Rear bumper hit again",
                )
                session.add_all([c1, c2])
                await session.flush()

                session.add_all(
                    [
                        ClaimImage(
                            claim_id=c1.id,
                            object_key="img/c1.png",
                            mime_type="image/png",
                            sha256="1" * 64,
                            perceptual_hash=h1,
                            size_bytes=len(png_bytes),
                        ),
                        ClaimImage(
                            claim_id=c2.id,
                            object_key="img/c2.jpg",
                            mime_type="image/jpeg",
                            sha256="2" * 64,
                            perceptual_hash=h2,
                            size_bytes=len(jpg_bytes),
                        ),
                    ]
                )
                run1 = WorkflowRun(
                    run_id="run-prior-1",
                    claim_id=c1.id,
                    thread_id="t-prior-1",
                    graph_version="demo-v2",
                    state_schema_version=5,
                    status="completed",
                )
                session.add(run1)
                await session.flush()
                ext1 = EstimateExtraction(
                    workflow_run_id=run1.id,
                    extraction_method="pdf_text",
                    status="succeeded",
                    reported_total=Decimal("12000.00"),
                )
                session.add(ext1)
                await session.flush()
                session.add(
                    EstimateExtractionItem(
                        estimate_extraction_id=ext1.id,
                        line_number=1,
                        description="Rear Bumper",
                        category="part",
                        normalized_part_key="BUMPER",
                        line_total=Decimal("12000.00"),
                    )
                )
                await session.commit()

                ev_repo = EvidenceRepository(session)
                hist_repo = ClaimHistoryRepository(session)
                similar = await ev_repo.find_similar_images_by_dhash(c2.id)
                cross = await hist_repo.find_cross_account_vehicle_claims(
                    current_claim_id=c2.id, customer_id=u2.id
                )
                repeat = await hist_repo.find_repeat_claimed_parts(current_claim_id=c2.id)

                assert len(similar) == 1
                assert similar[0]["claim_number"] == "CLM-PRIOR-1"
                assert len(cross) == 1
                assert cross[0]["claim_number"] == "CLM-PRIOR-1"
                assert any(item["part_key"] == "BUMPER" for item in repeat)
        finally:
            await engine.dispose()

    asyncio.run(exercise())


def test_fraud_scoring_catches_plate_and_class_mismatch_without_prior_claims() -> None:
    class WrongCarAgents(MockClaimAgents):
        async def damage_assessment(self, state):
            return {
                "status": "succeeded",
                "damaged_parts": ["BUMPER"],
                "severity": "moderate",
                "confidence": 0.95,
                "observed_vehicle_class": "compact_suv",
                "observed_registration": "DL01ZZ9999",
            }

    state = ClaimWorkflowInput.model_validate(
        {
            "claim_id": 88,
            "customer_id": 12,
            "policy_number": "POL002",
            "vehicle_make": "Maruti Suzuki",
            "vehicle_model": "Baleno",
            "vehicle_year": 2021,
            "vehicle_registration": "MH14PQ5544",
            "incident_at": "2026-12-08T10:00:00",
            "description": "Front bumper hit.",
            "evidence_refs": [
                {"evidence_id": 1, "kind": "image"},
                {"evidence_id": 2, "kind": "garage_estimate"},
            ],
            "reported_repair_amount": 15_000.0,
        }
    ).to_state("run-88", "thread-88")

    graph = build_claim_graph(WrongCarAgents(), MemorySaver())
    result = asyncio.run(
        graph.ainvoke(state, config={"configurable": {"thread_id": "t-wrong-car"}})
    )

    assert result["fraud_result"]["score"] >= 80
    assert result["fraud_result"]["category"] == "high"
    assert "photo_vehicle_class_mismatch" in result["fraud_result"]["evidence_risk_signals"]
    assert "photo_plate_mismatch" in result["fraud_result"]["evidence_risk_signals"]
    assert result["route"] == "manual_review"


def test_ctl_and_consumables_exclusion_route_to_manual_review() -> None:
    class HighEstimateAgents(MockClaimAgents):
        async def policy_verification(self, state):
            return {
                "status": "succeeded",
                "eligible": True,
                "verification_status": "independently_verified",
                "coverage_type": "comprehensive",
                "coverage_limit": 500_000.0,
                "deductible": 1_500.0,
                "behavior_flags": [],
                "zero_depreciation": False,
                "insured_declared_value": 400_000.0,
                "add_ons": ["Roadside assistance"],
                "coverage_summary": "Verified active comprehensive policy.",
            }

        async def damage_assessment(self, state):
            return {
                "status": "succeeded",
                "damaged_parts": ["BUMPER"],
                "severity": "severe",
                "confidence": 0.95,
            }

        async def estimate_extraction(self, state):
            return {
                "status": "succeeded",
                "reported_amount": 320_000.0,
                "manual_reported_amount": 320_000.0,
                "currency": "INR",
                "source_evidence_id": 2,
                "extraction_method": "pdf_vision_llm",
                "confidence": 0.95,
                "line_items": [
                    {
                        "description": "Front Bumper",
                        "category": "part",
                        "normalized_part_key": "BUMPER",
                        "quantity": 1.0,
                        "unit_amount": 318_000.0,
                        "line_total": 318_000.0,
                        "confidence": 0.95,
                        "source_page": 1,
                    },
                    {
                        "description": "Coolant & Fasteners",
                        "category": "other",
                        "normalized_part_key": None,
                        "quantity": 1.0,
                        "unit_amount": 2_000.0,
                        "line_total": 2_000.0,
                        "confidence": 0.95,
                        "source_page": 1,
                    },
                ],
            }

    async def load_catalog() -> RepairCostCatalog:
        return RepairCostCatalog(
            prices={},
            version="test-v3",
            taxonomy={
                "CONSUMABLES": RepairTaxonomyEntry(
                    scope_type="consumable",
                    scope_key="CONSUMABLES",
                    display_name="Consumables",
                    material_type="consumable",
                    default_depreciation_pct=Decimal("100.00"),
                    is_consumable=True,
                    synonyms=("COOLANT", "FASTENERS"),
                )
            },
            references=(
                RepairPriceReference(
                    reference_key="bumper",
                    scope_type="part",
                    scope_key="BUMPER",
                    make="Tata",
                    model="Nexon",
                    model_year=2022,
                    vehicle_class=None,
                    price_basis="illustrative",
                    minimum_amount=Decimal("10000"),
                    maximum_amount=Decimal("16000"),
                    currency="INR",
                    region="IN",
                    unit="each",
                    source_title="Benchmark",
                    source_url=None,
                    source_observed_at=None,
                    fixture_version="test-v3",
                    reference_origin="educational_fixture",
                ),
                RepairPriceReference(
                    reference_key="consumables",
                    scope_type="consumable",
                    scope_key="CONSUMABLES",
                    make=None,
                    model=None,
                    model_year=None,
                    vehicle_class="compact_suv",
                    price_basis="illustrative",
                    minimum_amount=Decimal("900"),
                    maximum_amount=Decimal("2800"),
                    currency="INR",
                    region="IN",
                    unit="per_vehicle",
                    source_title="Benchmark",
                    source_url=None,
                    source_observed_at=None,
                    fixture_version="test-v3",
                    reference_origin="educational_fixture",
                ),
            ),
        )

    state = ClaimWorkflowInput.model_validate(
        {
            "claim_id": 89,
            "customer_id": 12,
            "policy_number": "POL001",
            "vehicle_make": "Tata",
            "vehicle_model": "Nexon",
            "vehicle_year": 2022,
            "incident_at": "2026-12-08T10:00:00",
            "description": "Major front crash.",
            "evidence_refs": [
                {"evidence_id": 1, "kind": "image"},
                {"evidence_id": 2, "kind": "garage_estimate"},
            ],
            "reported_repair_amount": 320_000.0,
        }
    ).to_state("run-89", "thread-89")

    graph = build_claim_graph(
        HighEstimateAgents(),
        MemorySaver(),
        repair_cost_loader=load_catalog,
        market_research_enabled=True,
    )
    result = asyncio.run(graph.ainvoke(state, config={"configurable": {"thread_id": "t-ctl"}}))

    assert result["estimate_validation"]["constructive_total_loss_risk"] is True
    exclusions = result["estimate_validation"]["policy_exclusion_warnings"]
    assert any("consumables" in w.lower() for w in exclusions)
    assert any("Constructive Total Loss" in r for r in result["route_reasons"])
    assert result["route"] == "manual_review"
