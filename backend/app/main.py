import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.analytics import router as analytics_router
from app.api.auth import router as auth_router
from app.api.claims import router as claims_router
from app.api.evidence import router as evidence_router
from app.api.health import router as health_router
from app.api.policies import router as policies_router
from app.auth.ownership import PolicyOwnershipVerifier
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.session import dispose_database_engine, get_session_factory
from app.evidence.storage import DatabaseEvidenceStorage, LocalEvidenceStorage
from app.integrations.insurers import HttpInsurerPolicyVerifier
from app.workflow.agents import MockClaimAgents
from app.workflow.checkpointer import open_mysql_checkpointer
from app.workflow.claim_history import DatabaseClaimHistoryAgent
from app.workflow.evidence_documents import ClaimEvidenceDocumentLoader
from app.workflow.evidence_images import ClaimEvidenceImageLoader
from app.workflow.execution_audit import AgentExecutionAuditWriter
from app.workflow.graph import build_claim_graph
from app.workflow.market_repair_estimator import OpenAICompatibleMarketRepairEstimator
from app.workflow.openai_damage import OpenAICompatibleDamageAssessmentAgent
from app.workflow.openai_estimate_extraction import (
    OpenAICompatibleEstimateExtractionAgent,
)
from app.workflow.openai_estimate_validation import (
    OpenAICompatibleEstimateValidationAgent,
)
from app.workflow.openai_fraud import OpenAICompatibleFraudAnalysisAgent
from app.workflow.openai_intake import OpenAICompatibleClaimIntakeAgent
from app.workflow.openai_investigator import OpenAICompatibleInvestigatorAgent
from app.workflow.openai_policy import OpenAICompatiblePolicyInterpretationAgent
from app.workflow.policy_facts import ClaimPolicyFactsLoader
from app.workflow.repair_costs import RepairCostCatalogLoader


def create_app(
    *,
    policy_ownership_verifier: PolicyOwnershipVerifier | None = None,
) -> FastAPI:
    settings = get_settings()
    configure_logging(settings)
    owns_verifier = False
    effective_verifier: PolicyOwnershipVerifier | None = policy_ownership_verifier
    if effective_verifier is None and settings.insurer_api_base_url:
        effective_verifier = HttpInsurerPolicyVerifier(
            base_url=settings.insurer_api_base_url,
            api_key=(
                settings.insurer_api_key.get_secret_value()
                if settings.insurer_api_key is not None
                else None
            ),
        )
        owns_verifier = True
    allow_demo_confirmation = (
        settings.environment == "local"
        and not settings.strict_policy_verification
        and effective_verifier is None
    )

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        application.state.claim_graph = None
        try:
            if owns_verifier and hasattr(effective_verifier, "warm_up"):
                warmup_task = asyncio.create_task(effective_verifier.warm_up())
                application.state.background_tasks.add(warmup_task)
                warmup_task.add_done_callback(application.state.background_tasks.discard)
            if settings.database_url is None:
                yield
                return
            session_factory = get_session_factory()
            repair_cost_loader = RepairCostCatalogLoader(session_factory)
            evidence_storage = DatabaseEvidenceStorage(
                session_factory,
                fallback_local=LocalEvidenceStorage(settings.evidence_storage_path),
            )
            agents = MockClaimAgents(
                claim_intake_adapter=OpenAICompatibleClaimIntakeAgent(
                    api_key=settings.llm_api_key,
                    base_url=settings.llm_base_url,
                    model=settings.claim_intake_model,
                    trace_enabled=settings.agent_trace_enabled,
                ),
                damage_assessment_adapter=OpenAICompatibleDamageAssessmentAgent(
                    api_key=settings.llm_api_key,
                    base_url=settings.llm_base_url,
                    model=settings.damage_assessment_model,
                    image_loader=ClaimEvidenceImageLoader(
                        session_factory,
                        evidence_storage,
                    ),
                    part_catalog_loader=repair_cost_loader.load,
                    trace_enabled=settings.agent_trace_enabled,
                ),
                policy_interpretation_adapter=OpenAICompatiblePolicyInterpretationAgent(
                    api_key=settings.llm_api_key,
                    base_url=settings.llm_base_url,
                    model=settings.policy_interpretation_model,
                    policy_loader=ClaimPolicyFactsLoader(
                        session_factory,
                        allow_customer_confirmed_policy_demo=allow_demo_confirmation,
                        insurer_verifier=effective_verifier,
                    ).load,
                    trace_enabled=settings.agent_trace_enabled,
                ),
                estimate_extraction_adapter=OpenAICompatibleEstimateExtractionAgent(
                    api_key=settings.llm_api_key,
                    base_url=settings.llm_base_url,
                    model=settings.estimate_extraction_model,
                    document_loader=ClaimEvidenceDocumentLoader(
                        session_factory,
                        evidence_storage,
                    ),
                    part_catalog_loader=repair_cost_loader.load,
                    trace_enabled=settings.agent_trace_enabled,
                ),
                market_repair_estimator_adapter=(
                    OpenAICompatibleMarketRepairEstimator(
                        api_key=settings.llm_api_key,
                        tavily_api_key=settings.tavily_api_key,
                        base_url=settings.llm_base_url,
                        model=settings.market_estimation_model,
                        trace_enabled=settings.agent_trace_enabled,
                    )
                    if settings.tavily_api_key is not None and settings.llm_api_key is not None
                    else None
                ),
                claim_history_adapter=DatabaseClaimHistoryAgent(session_factory),
                estimate_validation_adapter=OpenAICompatibleEstimateValidationAgent(
                    api_key=settings.llm_api_key,
                    base_url=settings.llm_base_url,
                    model=settings.estimate_validation_model,
                    trace_enabled=settings.agent_trace_enabled,
                ),
                fraud_analysis_adapter=OpenAICompatibleFraudAnalysisAgent(
                    api_key=settings.llm_api_key,
                    base_url=settings.llm_base_url,
                    model=settings.fraud_analysis_model,
                    trace_enabled=settings.agent_trace_enabled,
                ),
                investigator_adapter=OpenAICompatibleInvestigatorAgent(
                    api_key=settings.llm_api_key,
                    base_url=settings.llm_base_url,
                    model=settings.investigator_model,
                    repair_cost_loader=repair_cost_loader.load,
                    trace_enabled=settings.agent_trace_enabled,
                ),
            )
            try:
                async with open_mysql_checkpointer(
                    settings.database_url.get_secret_value()
                ) as checkpointer:
                    application.state.claim_graph = build_claim_graph(
                        agents,
                        checkpointer,
                        trace_enabled=settings.agent_trace_enabled,
                        repair_cost_loader=repair_cost_loader.load,
                        market_research_enabled=True,
                        execution_recorder=AgentExecutionAuditWriter(session_factory),
                    )
                    yield
            finally:
                pending_tasks = list(getattr(application.state, "background_tasks", ()))
                for task in pending_tasks:
                    task.cancel()
                if pending_tasks:
                    await asyncio.gather(*pending_tasks, return_exceptions=True)
                await agents.aclose()
        finally:
            application.state.claim_graph = None
            if owns_verifier and hasattr(effective_verifier, "aclose"):
                await effective_verifier.aclose()
            await dispose_database_engine()

    application = FastAPI(title=settings.app_name, lifespan=lifespan)
    application.state.background_tasks: set[asyncio.Task[None]] = set()
    application.state.policy_ownership_verifier = effective_verifier
    application.state.allow_customer_confirmed_policy_demo = allow_demo_confirmation
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_origin_regex=(
            r"^http://(?:localhost|127\.0\.0\.1)(?::\d+)?$"
            if settings.environment == "local"
            else None
        ),
        allow_credentials=True,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )
    application.include_router(health_router)
    application.include_router(auth_router)
    application.include_router(claims_router)
    application.include_router(evidence_router)
    application.include_router(policies_router)
    application.include_router(analytics_router)
    return application


app = create_app()
