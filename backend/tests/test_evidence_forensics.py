import asyncio
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO

from langgraph.checkpoint.memory import MemorySaver
from PIL import Image
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.base import Base
from app.db.models import Claim, Policy, User
from app.evidence.forensics import (
    evaluate_claim_evidence_forensics,
    extract_document_forensics,
    extract_image_forensics,
)
from app.evidence.schemas import DocumentType
from app.evidence.service import EvidenceService
from app.evidence.storage import LocalEvidenceStorage
from app.evidence.validation import ValidatedEvidence
from app.repositories.analytics import AnalyticsRepository
from app.repositories.claims import EvidenceRepository
from app.workflow.agents import MockClaimAgents
from app.workflow.claim_history import DatabaseClaimHistoryAgent
from app.workflow.graph import build_claim_graph
from app.workflow.openai_investigator import investigation_triggers


def _make_jpeg_with_exif(
    *,
    make: str | None = "Samsung",
    model: str | None = "Galaxy S24",
    software: str | None = None,
    dt_original: str | None = None,
    include_gps: bool = False,
) -> bytes:
    img = Image.new("RGB", (64, 48), color=(30, 80, 140))
    exif = Image.Exif()
    if make:
        exif[271] = make  # Make
    if model:
        exif[272] = model  # Model
    if software:
        exif[305] = software  # Software
    if dt_original:
        exif[306] = dt_original  # DateTime
        exif[36867] = dt_original  # DateTimeOriginal (accepted in main/sub IFD by PIL)
    if include_gps:
        exif[0x8825] = {
            1: "N",
            2: (28.0, 36.0, 0.0),
            3: "E",
            4: (77.0, 12.0, 0.0),
        }
    buf = BytesIO()
    img.save(buf, format="JPEG", exif=exif.tobytes())
    return buf.getvalue()


def _make_clean_webp() -> bytes:
    img = Image.new("RGB", (64, 48), color=(120, 40, 40))
    buf = BytesIO()
    img.save(buf, format="WEBP")
    return buf.getvalue()


def _make_pdf_with_metadata(
    *,
    creator: str,
    producer: str,
    creation_date: str,
    mod_date: str,
) -> bytes:
    objects = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        (
            b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 400 400] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj\n"
        ),
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
        (
            b"5 0 obj << /Length 44 >> stream\n"
            b"BT /F1 12 Tf 40 350 Td (Estimate) Tj ET\nendstream\nendobj\n"
        ),
        (
            f"6 0 obj << /Creator ({creator}) /Producer ({producer}) "
            f"/CreationDate ({creation_date}) /ModDate ({mod_date}) >> endobj\n"
        ).encode("latin-1"),
    ]
    buf = BytesIO()
    buf.write(b"%PDF-1.4\n")
    offsets: list[int] = []
    for obj in objects:
        offsets.append(buf.tell())
        buf.write(obj)
    xref_pos = buf.tell()
    buf.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for offset in offsets:
        buf.write(f"{offset:010d} 00000 n \n".encode("ascii"))
    buf.write(
        (
            f"trailer << /Size {len(objects) + 1} /Root 1 0 R /Info 6 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode("ascii")
    )
    return buf.getvalue()


def test_extract_image_forensics_exif_camera_software_and_gps() -> None:
    jpeg_bytes = _make_jpeg_with_exif(
        software="Adobe Photoshop 25.0",
        dt_original="2026:12:01 14:20:00",
        include_gps=True,
    )
    meta = extract_image_forensics(jpeg_bytes, "image/jpeg")
    assert meta["has_exif"] is True
    assert meta["camera_make"] == "Samsung"
    assert meta["camera_model"] == "Galaxy S24"
    assert meta["software"] == "Adobe Photoshop 25.0"
    assert meta["captured_date"] == "2026-12-01"
    assert meta["has_gps"] is True
    assert meta["gps_coordinates"] == {"lat": 28.6, "lon": 77.2}
    assert "photo_editing_software_detected" in meta["flags"]
    assert "spoofed_camera_exif_suspected" in meta["flags"]


def test_c2pa_ai_provenance_and_hardware_makernote_detection() -> None:
    # 1) PNG with XMP trainedAlgorithmicMedia AI marker
    img = Image.new("RGB", (64, 48), color=(90, 90, 90))
    from PIL import PngImagePlugin

    png_info = PngImagePlugin.PngInfo()
    png_info.add_text(
        "XML:com.adobe.xmp",
        "<x:xmpmeta><iptcExt:DigitalSourceType>trainedAlgorithmicMedia</iptcExt:DigitalSourceType></x:xmpmeta>",
    )
    buf = BytesIO()
    img.save(buf, format="PNG", pnginfo=png_info)
    c2pa_meta = extract_image_forensics(buf.getvalue(), "image/png")
    assert "c2pa_ai_provenance_detected" in c2pa_meta["flags"]
    assert c2pa_meta["ai_provenance_marker"] == "trainedalgorithmicmedia"

    # 2) Authentic camera EXIF with ExposureTime & MakerNote IFD tags
    real_exif = Image.Exif()
    real_exif[271] = "Samsung"
    real_exif[272] = "Galaxy S24"
    real_exif[33434] = 0.008  # ExposureTime
    real_exif[37500] = b"SAMSUNG_MAKER_BLOB"  # MakerNote
    real_buf = BytesIO()
    img.save(real_buf, format="JPEG", exif=real_exif.tobytes())
    real_meta = extract_image_forensics(real_buf.getvalue(), "image/jpeg")
    assert real_meta["has_hardware_provenance"] is True
    assert "spoofed_camera_exif_suspected" not in real_meta["flags"]


def test_extract_image_forensics_stripped_exif_webp() -> None:
    webp_bytes = _make_clean_webp()
    meta = extract_image_forensics(webp_bytes, "image/webp")
    assert meta["has_exif"] is False
    assert meta["flags"] == ["photo_exif_stripped"]


def test_extract_pdf_forensics_editor_and_mod_after_creation() -> None:
    pdf_bytes = _make_pdf_with_metadata(
        creator="Canva",
        producer="iLovePDF Editor",
        creation_date="D:20261201100000Z",
        mod_date="D:20261209123000Z",
    )
    meta = extract_document_forensics(pdf_bytes, "application/pdf")
    assert meta["page_count"] == 1
    assert meta["creator"] == "Canva"
    assert meta["producer"] == "iLovePDF Editor"
    assert meta["creation_date"] == "2026-12-01"
    assert meta["mod_date"] == "2026-12-09"
    assert "pdf_editing_tool_detected" in meta["flags"]
    assert "pdf_modified_after_creation" in meta["flags"]


def test_forensics_workflow_scoring_and_investigator_integration(tmp_path) -> None:
    async def exercise() -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            sf = async_sessionmaker(engine, expire_on_commit=False)

            async with sf() as session:
                customer = User(email="driver@example.com", role="customer", is_active=True)
                session.add(customer)
                await session.flush()

                policy = Policy(
                    customer_id=customer.id,
                    policy_number="BAL-FOR-01",
                    vehicle_registration="MH14FO1111",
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
                    customer_id=customer.id,
                    policy_id=policy.id,
                    claim_number="CLM-FOR-1",
                    status="draft",
                    incident_at=datetime(2026, 12, 8, 18, 0, 0),
                    description="Rear bumper damage in parking lot.",
                    reported_repair_amount=Decimal("25000.00"),
                )
                session.add(claim)
                await session.flush()

                storage = LocalEvidenceStorage(tmp_path)
                evidence_svc = EvidenceService(session, storage)
                bad_jpeg = _make_jpeg_with_exif(
                    software="Adobe Photoshop 25.0",
                    dt_original="2026:12:01 10:00:00",
                )
                bad_pdf = _make_pdf_with_metadata(
                    creator="Canva",
                    producer="Smallpdf",
                    creation_date="D:20261202090000Z",
                    mod_date="D:20261209110000Z",
                )
                img = await evidence_svc.upload_image(
                    claim_id=claim.id,
                    customer_id=customer.id,
                    upload=ValidatedEvidence(bad_jpeg, "image/jpeg", ".jpg"),
                )
                doc = await evidence_svc.upload_document(
                    claim_id=claim.id,
                    customer_id=customer.id,
                    document_type=DocumentType.GARAGE_ESTIMATE,
                    upload=ValidatedEvidence(bad_pdf, "application/pdf", ".pdf"),
                )
                await session.commit()

                assert img.forensics_metadata is not None
                assert doc.forensics_metadata is not None

                forensics_eval = await EvidenceRepository(session).inspect_evidence_forensics(
                    claim.id, incident_at=claim.incident_at
                )
                assert "photo_captured_before_incident" in forensics_eval["tamper_signals"]
                assert "photo_editing_software_detected" in forensics_eval["tamper_signals"]
                assert "pdf_editing_tool_detected" in forensics_eval["tamper_signals"]
                assert "pdf_modified_after_creation" in forensics_eval["tamper_signals"]
                assert "pdf_created_before_incident" in forensics_eval["tamper_signals"]

                history_agent = DatabaseClaimHistoryAgent(sf)
                graph = build_claim_graph(
                    MockClaimAgents(claim_history_adapter=history_agent), MemorySaver()
                )
                initial_state = {
                    "claim_id": claim.id,
                    "customer_id": customer.id,
                    "workflow_run_id": "run-for-1",
                    "thread_id": "t-for-1",
                    "graph_version": "demo-v2",
                    "state_schema_version": 5,
                    "policy_number": policy.policy_number,
                    "vehicle_make": policy.vehicle_make,
                    "vehicle_model": policy.vehicle_model,
                    "vehicle_year": policy.vehicle_year,
                    "vehicle_registration": policy.vehicle_registration,
                    "incident_at": claim.incident_at.isoformat(),
                    "description": claim.description,
                    "evidence_refs": [
                        {"evidence_id": img.id, "kind": "image"},
                        {"evidence_id": doc.id, "kind": "garage_estimate"},
                    ],
                    "reported_repair_amount": 25000.0,
                    "review_decisions": [],
                    "errors": [],
                    "warnings": [],
                }
                # Test history integration directly + graph scoring & investigator triggers
                history_res = await history_agent.claim_history(initial_state)
                assert "evidence_forensics" in history_res
                triggers = investigation_triggers(
                    {**initial_state, "claim_history": history_res}
                )
                assert "evidence_metadata_tampering" in triggers

                final_state = await graph.ainvoke(
                    initial_state,
                    config={"configurable": {"thread_id": "t-for-1"}},
                )
                assert final_state["route"] == "manual_review"
                fraud = final_state["fraud_result"]
                assert fraud["score"] >= 80
                assert "photo_exif_timeline_conflict" in fraud["evidence_risk_signals"]
                assert "edited_photo_metadata_detected" in fraud["evidence_risk_signals"]
                assert "pdf_tampering_or_editor_detected" in fraud["evidence_risk_signals"]

                # Clean stripped WEBP without tamper should not trigger manual review floor
                clean_eval = evaluate_claim_evidence_forensics(
                    image_items=[
                        {
                            "evidence_id": 99,
                            "forensics_metadata": extract_image_forensics(
                                _make_clean_webp(), "image/webp"
                            ),
                        }
                    ],
                    document_items=[],
                    incident_at="2026-12-08",
                )
                assert clean_eval["tamper_signals"] == []
                assert clean_eval["warnings"] == []

                overview = await AnalyticsRepository(session).get_overview()
                assert overview.ai_health.forensics_anomaly_hits == 0
                assert overview.ai_health.synthetic_or_spoofed_media_hits == 0
        finally:
            await engine.dispose()

    asyncio.run(exercise())


def test_provenance_guardrails_block_spoofed_and_unverified_stp(tmp_path) -> None:
    from app.workflow.garage_registry import verify_garage_provenance

    assert verify_garage_provenance("Sahyadri Authorized Hyundai Bodyshop")["status"] == (
        "empaneled_network"
    )
    assert verify_garage_provenance("Fake Roadside Auto Shed")["status"] == "unverified_external"

    async def exercise() -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            sf = async_sessionmaker(engine, expire_on_commit=False)

            async with sf() as session:
                customer = User(email="stp-check@example.com", role="customer", is_active=True)
                session.add(customer)
                await session.flush()

                policy = Policy(
                    customer_id=customer.id,
                    policy_number="HYN-PROV-01",
                    vehicle_registration="MH15CD7788",
                    vehicle_make="Hyundai",
                    vehicle_model="i20",
                    vehicle_year=2020,
                    status="active",
                    coverage_type="comprehensive",
                    start_date=date(2026, 1, 1),
                    end_date=date(2026, 12, 31),
                    coverage_limit=Decimal("380000.00"),
                    deductible=Decimal("1500.00"),
                    zero_dep=False,
                    insurer_name="Claimwise Motor Assurance",
                )
                session.add(policy)
                await session.flush()

                claim = Claim(
                    customer_id=customer.id,
                    policy_id=policy.id,
                    claim_number="CLM-PROV-1",
                    status="draft",
                    incident_at=datetime(2026, 12, 19, 15, 0, 0),
                    description="Front bumper scuff.",
                    reported_repair_amount=Decimal("20000.00"),
                )
                session.add(claim)
                await session.flush()

                storage = LocalEvidenceStorage(tmp_path)
                evidence_svc = EvidenceService(session, storage)
                live_img = await evidence_svc.upload_image(
                    claim_id=claim.id,
                    customer_id=customer.id,
                    upload=ValidatedEvidence(_make_clean_webp(), "image/webp", ".webp"),
                    capture_source="live_camera",
                )
                doc = await evidence_svc.upload_document(
                    claim_id=claim.id,
                    customer_id=customer.id,
                    document_type=DocumentType.GARAGE_ESTIMATE,
                    upload=ValidatedEvidence(
                        _make_pdf_with_metadata(
                            creator="AutoBill DMS",
                            producer="Workshop ERP",
                            creation_date="D:20261220100000Z",
                            mod_date="D:20261220100000Z",
                        ),
                        "application/pdf",
                        ".pdf",
                    ),
                )
                await session.commit()

                ev_eval = await EvidenceRepository(session).inspect_evidence_forensics(
                    claim.id, incident_at=claim.incident_at
                )
                assert ev_eval["has_live_or_hardware_provenance"] is True
                assert ev_eval["unverified_gallery_upload"] is False

                # Vision AI flagging suspected_synthetic_or_ai should force High Risk & block STP
                class SyntheticDamageAdapter:
                    model = "qwen.qwen3-vl-235b-a22b"

                    async def damage_assessment(self, state):
                        return {
                            "status": "succeeded",
                            "damaged_parts": ["BUMPER"],
                            "severity": "moderate",
                            "confidence": 0.92,
                            "photo_authenticity": "suspected_synthetic_or_ai",
                            "authenticity_cues": ["garbled background shop signs"],
                        }

                history_agent = DatabaseClaimHistoryAgent(sf)
                graph = build_claim_graph(
                    MockClaimAgents(
                        damage_assessment_adapter=SyntheticDamageAdapter(),
                        claim_history_adapter=history_agent,
                    ),
                    MemorySaver(),
                )
                result = await graph.ainvoke(
                    {
                        "claim_id": claim.id,
                        "customer_id": customer.id,
                        "workflow_run_id": "run-prov-1",
                        "thread_id": "t-prov-1",
                        "graph_version": "demo-v2",
                        "state_schema_version": 5,
                        "policy_number": policy.policy_number,
                        "vehicle_make": policy.vehicle_make,
                        "vehicle_model": policy.vehicle_model,
                        "vehicle_year": policy.vehicle_year,
                        "vehicle_registration": policy.vehicle_registration,
                        "incident_at": claim.incident_at.isoformat(),
                        "description": claim.description,
                        "evidence_refs": [
                            {"evidence_id": live_img.id, "kind": "image"},
                            {"evidence_id": doc.id, "kind": "garage_estimate"},
                        ],
                        "reported_repair_amount": 20000.0,
                        "review_decisions": [],
                        "errors": [],
                        "warnings": [],
                    },
                    config={"configurable": {"thread_id": "t-prov-1"}},
                )
                assert result["route"] == "manual_review"
                assert result["fraud_result"]["score"] >= 71
                assert "ai_or_synthetic_image_detected" in (
                    result["fraud_result"]["evidence_risk_signals"]
                )
                assert "synthetic_or_spoofed_media" in investigation_triggers(result)
        finally:
            await engine.dispose()

    asyncio.run(exercise())
