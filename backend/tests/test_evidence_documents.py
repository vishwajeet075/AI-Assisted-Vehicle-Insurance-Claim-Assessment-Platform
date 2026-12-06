import asyncio
from datetime import date

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.base import Base
from app.db.models import Claim, ClaimDocument, Policy, User
from app.evidence.storage import LocalEvidenceStorage
from app.workflow.agents import AgentExecutionError
from app.workflow.evidence_documents import ClaimEvidenceDocumentLoader
from app.workflow.schemas import ClaimWorkflowInput


def test_estimate_loader_reads_only_claim_scoped_garage_estimate(tmp_path) -> None:
    async def exercise() -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)

            session_factory = async_sessionmaker(engine, expire_on_commit=False)
            storage = LocalEvidenceStorage(tmp_path)
            async with session_factory() as session:
                customer = User(email="estimate.loader@example.test", role="customer")
                policy = Policy(
                    customer=customer,
                    policy_number="LOAD001",
                    vehicle_registration="LOAD001",
                    vehicle_make="Demo",
                    vehicle_model="Vehicle",
                    vehicle_year=2024,
                    status="active",
                    coverage_type="comprehensive",
                    start_date=date(2025, 1, 1),
                    end_date=date(2027, 1, 1),
                    coverage_limit=100_000,
                    deductible=1_000,
                    zero_dep=False,
                )
                claim = Claim(
                    customer=customer,
                    policy=policy,
                    claim_number="CLM-LOAD-001",
                    status="submitted",
                    description="Synthetic estimate evidence test.",
                )
                session.add(claim)
                await session.flush()
                content = b"%PDF-1.4\nsynthetic estimate bytes"
                object_key = await storage.store(claim.id, content, ".pdf")
                document = ClaimDocument(
                    claim_id=claim.id,
                    object_key=object_key,
                    document_type="garage_estimate",
                    mime_type="application/pdf",
                    sha256="d" * 64,
                    size_bytes=len(content),
                )
                session.add(document)
                await session.commit()

                state = ClaimWorkflowInput.model_validate(
                    {
                        "claim_id": claim.id,
                        "customer_id": customer.id,
                        "policy_number": policy.policy_number,
                        "description": claim.description,
                        "evidence_refs": [
                            {"evidence_id": document.id, "kind": "garage_estimate"}
                        ],
                    }
                ).to_state("run-load-1", "thread-load-1")

            loader = ClaimEvidenceDocumentLoader(session_factory, storage)
            loaded = await loader.load_document(state)
            assert loaded.evidence_id == document.id
            assert loaded.mime_type == "application/pdf"
            assert loaded.content == content

            wrong_claim_state = dict(state)
            wrong_claim_state["claim_id"] = claim.id + 100
            with pytest.raises(AgentExecutionError, match="could not be found"):
                await loader.load_document(wrong_claim_state)
        finally:
            await engine.dispose()

    asyncio.run(exercise())


def test_estimate_loader_uses_the_most_recent_estimate_document(tmp_path) -> None:
    async def exercise() -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            session_factory = async_sessionmaker(engine, expire_on_commit=False)
            storage = LocalEvidenceStorage(tmp_path)
            async with session_factory() as session:
                customer = User(email="estimate.latest@example.test", role="customer")
                policy = Policy(
                    customer=customer,
                    policy_number="LATEST001",
                    vehicle_registration="LATEST001",
                    vehicle_make="Demo",
                    vehicle_model="Vehicle",
                    vehicle_year=2024,
                    status="active",
                    coverage_type="comprehensive",
                    start_date=date(2025, 1, 1),
                    end_date=date(2027, 1, 1),
                    coverage_limit=100_000,
                    deductible=1_000,
                    zero_dep=False,
                )
                claim = Claim(
                    customer=customer,
                    policy=policy,
                    claim_number="CLM-LATEST-001",
                    status="submitted",
                    description="Synthetic estimate document test.",
                )
                session.add(claim)
                await session.flush()
                old_content = b"%PDF-1.4\nolder estimate"
                new_content = b"%PDF-1.4\nlatest estimate"
                old_key = await storage.store(claim.id, old_content, ".pdf")
                new_key = await storage.store(claim.id, new_content, ".pdf")
                old_document = ClaimDocument(
                    claim_id=claim.id,
                    object_key=old_key,
                    document_type="garage_estimate",
                    mime_type="application/pdf",
                    sha256="e" * 64,
                    size_bytes=len(old_content),
                )
                new_document = ClaimDocument(
                    claim_id=claim.id,
                    object_key=new_key,
                    document_type="garage_estimate",
                    mime_type="application/pdf",
                    sha256="f" * 64,
                    size_bytes=len(new_content),
                )
                session.add_all([old_document, new_document])
                await session.commit()
                state = ClaimWorkflowInput.model_validate(
                    {
                        "claim_id": claim.id,
                        "customer_id": customer.id,
                        "policy_number": policy.policy_number,
                        "description": claim.description,
                        "evidence_refs": [
                            {"evidence_id": old_document.id, "kind": "garage_estimate"},
                            {"evidence_id": new_document.id, "kind": "garage_estimate"},
                        ],
                    }
                ).to_state("run-load-2", "thread-load-2")

            loaded = await ClaimEvidenceDocumentLoader(session_factory, storage).load_document(
                state
            )
            assert loaded.evidence_id == new_document.id
            assert loaded.content == new_content
        finally:
            await engine.dispose()

    asyncio.run(exercise())
