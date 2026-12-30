from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.mysql import LONGBLOB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        Index("ix_users_role_created_at", "role", "created_at"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, nullable=False)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="customer")
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="1"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )

    policies: Mapped[list["Policy"]] = relationship(back_populates="customer")
    claims: Mapped[list["Claim"]] = relationship(back_populates="customer")
    claim_history: Mapped[list["ClaimHistory"]] = relationship(back_populates="customer")


class Policy(Base):
    __tablename__ = "policies"
    __table_args__ = (
        Index("ix_policies_customer_id_status", "customer_id", "status"),
        Index("ix_policies_end_date", "end_date"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    policy_number: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    vehicle_registration: Mapped[str] = mapped_column(String(32), nullable=False)
    vehicle_make: Mapped[str] = mapped_column(String(80), nullable=False)
    vehicle_model: Mapped[str] = mapped_column(String(80), nullable=False)
    vehicle_year: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    coverage_type: Mapped[str] = mapped_column(String(32), nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    coverage_limit: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    deductible: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    zero_dep: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    insurer_name: Mapped[str | None] = mapped_column(String(160))
    insured_name: Mapped[str | None] = mapped_column(String(160))
    variant: Mapped[str | None] = mapped_column(String(80))
    fuel_type: Mapped[str | None] = mapped_column(String(40))
    insured_declared_value: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    ncb_percentage: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    extras_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    source_document_id: Mapped[int | None] = mapped_column(
        ForeignKey("policy_documents.id", ondelete="SET NULL")
    )
    extraction_status: Mapped[str | None] = mapped_column(String(32))
    extraction_confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    verification_status: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )

    customer: Mapped[User] = relationship(back_populates="policies")
    claims: Mapped[list["Claim"]] = relationship(back_populates="policy")


class PolicyDocument(Base):
    __tablename__ = "policy_documents"
    __table_args__ = (
        Index("ix_policy_documents_customer_created", "customer_id", "created_at"),
        Index("ix_policy_documents_sha256", "sha256"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(100), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    object_key: Mapped[str] = mapped_column(String(255), nullable=False)
    page_count: Mapped[int | None] = mapped_column(Integer)
    parse_status: Mapped[str] = mapped_column(String(32), nullable=False)
    extraction_status: Mapped[str] = mapped_column(String(32), nullable=False)
    extraction_confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    extraction_method: Mapped[str | None] = mapped_column(String(24))
    model_name: Mapped[str | None] = mapped_column(String(100))
    prompt_version: Mapped[str | None] = mapped_column(String(32))
    extracted_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    error_code: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )


class Claim(Base):
    __tablename__ = "claims"
    __table_args__ = (
        Index("ix_claims_customer_id_created_at", "customer_id", "created_at"),
        Index("ix_claims_status_created_at", "status", "created_at"),
        Index("ix_claims_policy_id", "policy_id"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    policy_id: Mapped[int] = mapped_column(
        ForeignKey("policies.id", ondelete="RESTRICT"), nullable=False
    )
    claim_number: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft")
    incident_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    description: Mapped[str] = mapped_column(Text, nullable=False)
    reported_repair_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )

    customer: Mapped[User] = relationship(back_populates="claims")
    policy: Mapped[Policy] = relationship(back_populates="claims")
    images: Mapped[list["ClaimImage"]] = relationship(
        back_populates="claim", cascade="all, delete-orphan"
    )
    documents: Mapped[list["ClaimDocument"]] = relationship(
        back_populates="claim", cascade="all, delete-orphan"
    )


class WorkflowRun(Base):
    __tablename__ = "workflow_runs"
    __table_args__ = (
        Index("ix_workflow_runs_claim_created_at", "claim_id", "created_at"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(36), unique=True, nullable=False)
    claim_id: Mapped[int] = mapped_column(
        ForeignKey("claims.id", ondelete="CASCADE"), nullable=False
    )
    thread_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    graph_version: Mapped[str] = mapped_column(String(32), nullable=False)
    state_schema_version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    route: Mapped[str | None] = mapped_column(String(40))
    fraud_score: Mapped[int | None] = mapped_column(Integer)
    recommended_payout: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    route_reasons: Mapped[list[str] | None] = mapped_column(JSON)
    assessment_summary: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    error_code: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )


class AgentExecutionLog(Base):
    __tablename__ = "agent_execution_logs"
    __table_args__ = (
        Index("ix_agent_execution_logs_run_created", "workflow_run_id", "started_at"),
        Index("ix_agent_execution_logs_node_status", "node_name", "status"),
        Index(
            "uq_agent_execution_logs_run_node_attempt",
            "workflow_run_id",
            "node_name",
            "attempt_number",
            unique=True,
        ),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workflow_run_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("workflow_runs.run_id", ondelete="CASCADE"),
        nullable=False,
    )
    node_name: Mapped[str] = mapped_column(String(80), nullable=False)
    agent_name: Mapped[str] = mapped_column(String(80), nullable=False)
    model_name: Mapped[str] = mapped_column(String(160), nullable=False)
    prompt_version: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    error_code: Mapped[str | None] = mapped_column(String(100))
    retryable: Mapped[bool | None] = mapped_column(Boolean)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )


class EstimateExtraction(Base):
    __tablename__ = "estimate_extractions"
    __table_args__ = (
        Index("ix_estimate_extractions_document", "source_document_id"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workflow_run_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("workflow_runs.run_id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    source_document_id: Mapped[int | None] = mapped_column(
        ForeignKey("claim_documents.id", ondelete="SET NULL")
    )
    extraction_method: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    currency: Mapped[str | None] = mapped_column(String(3))
    garage_name: Mapped[str | None] = mapped_column(String(160))
    reported_total: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    extracted_total: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    error_code: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )


class EstimateExtractionItem(Base):
    __tablename__ = "estimate_extraction_items"
    __table_args__ = (
        Index(
            "uq_estimate_extraction_items_line_number",
            "estimate_extraction_id",
            "line_number",
            unique=True,
        ),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    estimate_extraction_id: Mapped[int] = mapped_column(
        ForeignKey("estimate_extractions.id", ondelete="CASCADE"), nullable=False
    )
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    normalized_part_key: Mapped[str | None] = mapped_column(String(64))
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(10, 3))
    unit_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    line_total: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    source_page: Mapped[int | None] = mapped_column(Integer)


class EstimateValidation(Base):
    __tablename__ = "estimate_validations"
    __table_args__ = ({"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workflow_run_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("workflow_runs.run_id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    estimate_extraction_id: Mapped[int | None] = mapped_column(
        ForeignKey("estimate_extractions.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    expected_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    expected_min_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    expected_max_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    reported_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    variance_score: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    repair_cost_version: Mapped[str | None] = mapped_column(String(32))
    unpriced_parts: Mapped[list[str] | None] = mapped_column(JSON)
    market_research_status: Mapped[str | None] = mapped_column(String(24))
    market_range_position: Mapped[str | None] = mapped_column(String(16))
    market_evidence_coverage: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    market_cost_breakdown: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    market_sources: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON)
    market_notes: Mapped[str | None] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text)
    error_code: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )


class FraudAssessment(Base):
    __tablename__ = "fraud_assessments"
    __table_args__ = (
        Index("ix_fraud_assessments_category_score", "category", "score"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workflow_run_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("workflow_runs.run_id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    score: Mapped[int | None] = mapped_column(Integer)
    category: Mapped[str | None] = mapped_column(String(16))
    feature_scores: Mapped[dict[str, float] | None] = mapped_column(JSON)
    anomaly_indicators: Mapped[list[str] | None] = mapped_column(JSON)
    summary: Mapped[str | None] = mapped_column(Text)
    error_code: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )


class SettlementResult(Base):
    __tablename__ = "settlement_results"
    __table_args__ = ({"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workflow_run_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("workflow_runs.run_id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    expected_cost: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    reported_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    approved_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    coverage_limit: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    deductible: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    recommended_payout: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    rule_version: Mapped[str | None] = mapped_column(String(40))
    error_code: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )


class ClaimReview(Base):
    __tablename__ = "claim_reviews"
    __table_args__ = (
        Index("ix_claim_reviews_run_created", "workflow_run_id", "created_at"),
        Index("ix_claim_reviews_reviewer_created", "reviewer_id", "created_at"),
        UniqueConstraint(
            "workflow_run_id",
            "review_sequence",
            name="uq_claim_reviews_run_sequence",
        ),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workflow_run_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("workflow_runs.run_id", ondelete="CASCADE"),
        nullable=False,
    )
    reviewer_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    reviewer_role: Mapped[str] = mapped_column(
        String(32), nullable=False, default="unknown", server_default="unknown"
    )
    evidence_snapshot: Mapped[dict[str, list[int]] | None] = mapped_column(JSON)
    review_sequence: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    recommended_route: Mapped[str] = mapped_column(String(40), nullable=False)
    decision: Mapped[str] = mapped_column(String(32), nullable=False)
    comment: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )


class ClaimTimelineEvent(Base):
    __tablename__ = "claim_timeline_events"
    __table_args__ = (
        Index("ix_claim_timeline_claim_created", "claim_id", "created_at", "id"),
        UniqueConstraint("event_key", name="uq_claim_timeline_event_key"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    claim_id: Mapped[int] = mapped_column(
        ForeignKey("claims.id", ondelete="CASCADE"), nullable=False
    )
    workflow_run_id: Mapped[str | None] = mapped_column(
        ForeignKey("workflow_runs.run_id", ondelete="SET NULL"), nullable=True
    )
    event_key: Mapped[str] = mapped_column(String(180), nullable=False)
    event_type: Mapped[str] = mapped_column(String(48), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )


class ClaimImage(Base):
    __tablename__ = "claim_images"
    __table_args__ = (
        Index("ix_claim_images_claim_id_created_at", "claim_id", "created_at"),
        Index("ix_claim_images_sha256", "sha256"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    claim_id: Mapped[int] = mapped_column(
        ForeignKey("claims.id", ondelete="CASCADE"), nullable=False
    )
    object_key: Mapped[str] = mapped_column(String(512), unique=True, nullable=False)
    mime_type: Mapped[str] = mapped_column(String(100), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    perceptual_hash: Mapped[str | None] = mapped_column(String(16), nullable=True)
    forensics_metadata: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    quality_status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )

    claim: Mapped[Claim] = relationship(back_populates="images")


class ClaimDocument(Base):
    __tablename__ = "claim_documents"
    __table_args__ = (
        Index("ix_claim_documents_claim_id_type", "claim_id", "document_type"),
        Index("ix_claim_documents_sha256", "sha256"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    claim_id: Mapped[int] = mapped_column(
        ForeignKey("claims.id", ondelete="CASCADE"), nullable=False
    )
    object_key: Mapped[str] = mapped_column(String(512), unique=True, nullable=False)
    document_type: Mapped[str] = mapped_column(String(40), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(100), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    forensics_metadata: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    parse_status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )

    claim: Mapped[Claim] = relationship(back_populates="documents")


class ClaimHistory(Base):
    __tablename__ = "claim_history"
    __table_args__ = (
        Index("ix_claim_history_customer_date", "customer_id", "claim_date"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    mock_reference: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    claim_date: Mapped[date] = mapped_column(Date, nullable=False)
    claim_type: Mapped[str] = mapped_column(String(40), nullable=False)
    reported_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)

    customer: Mapped[User] = relationship(back_populates="claim_history")


class RepairCostMaster(Base):
    __tablename__ = "repair_cost_master"
    __table_args__ = (
        Index("ix_repair_cost_master_active_version", "active", "fixture_version"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    part_key: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    unit_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    fixture_version: Mapped[str] = mapped_column(String(32), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )


class RepairPriceReference(Base):
    __tablename__ = "repair_price_references"
    __table_args__ = (
        Index(
            "ix_repair_price_references_lookup",
            "active",
            "scope_type",
            "scope_key",
            "make",
            "model",
            "model_year",
            "vehicle_class",
        ),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    reference_key: Mapped[str] = mapped_column(String(240), unique=True, nullable=False)
    scope_type: Mapped[str] = mapped_column(String(16), nullable=False)
    scope_key: Mapped[str] = mapped_column(String(64), nullable=False)
    make: Mapped[str | None] = mapped_column(String(80))
    model: Mapped[str | None] = mapped_column(String(80))
    model_year: Mapped[int | None] = mapped_column(Integer)
    vehicle_class: Mapped[str | None] = mapped_column(String(32))
    price_basis: Mapped[str] = mapped_column(String(16), nullable=False)
    minimum_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    maximum_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    region: Mapped[str] = mapped_column(String(8), nullable=False, default="IN")
    unit: Mapped[str] = mapped_column(String(24), nullable=False)
    source_title: Mapped[str] = mapped_column(String(240), nullable=False)
    source_url: Mapped[str | None] = mapped_column(String(1000))
    source_observed_at: Mapped[date | None] = mapped_column(Date)
    reference_origin: Mapped[str] = mapped_column(
        String(24), nullable=False, default="public_source", server_default="public_source"
    )
    fixture_version: Mapped[str] = mapped_column(String(32), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )


class VehicleCatalog(Base):
    __tablename__ = "vehicle_catalog"
    __table_args__ = (
        UniqueConstraint(
            "make",
            "model",
            "year_from",
            "year_to",
            name="uq_vehicle_catalog_range",
        ),
        Index("ix_vehicle_catalog_lookup", "active", "make", "model"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    make: Mapped[str] = mapped_column(String(80), nullable=False)
    model: Mapped[str] = mapped_column(String(80), nullable=False)
    year_from: Mapped[int] = mapped_column(Integer, nullable=False)
    year_to: Mapped[int] = mapped_column(Integer, nullable=False)
    vehicle_class: Mapped[str] = mapped_column(String(32), nullable=False)
    segment: Mapped[str] = mapped_column(String(32), nullable=False, default="mass")
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )


class RepairTaxonomy(Base):
    __tablename__ = "repair_taxonomy"
    __table_args__ = (
        Index("ix_repair_taxonomy_scope", "active", "scope_type", "scope_key"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scope_type: Mapped[str] = mapped_column(String(16), nullable=False)
    scope_key: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    material_type: Mapped[str] = mapped_column(String(32), nullable=False)
    default_depreciation_pct: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, default=Decimal("0.00")
    )
    is_consumable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    synonyms_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )


class CatalogPriceEntry(Base):
    __tablename__ = "catalog_price_entries"
    __table_args__ = (
        Index(
            "ix_catalog_price_entries_lookup",
            "active",
            "taxonomy_id",
            "vehicle_catalog_id",
            "vehicle_class",
        ),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    entry_key: Mapped[str] = mapped_column(String(240), unique=True, nullable=False)
    taxonomy_id: Mapped[int] = mapped_column(
        ForeignKey("repair_taxonomy.id", ondelete="RESTRICT"), nullable=False
    )
    vehicle_catalog_id: Mapped[int | None] = mapped_column(
        ForeignKey("vehicle_catalog.id", ondelete="RESTRICT"), nullable=True
    )
    vehicle_class: Mapped[str | None] = mapped_column(String(32), nullable=True)
    variant_scope: Mapped[str] = mapped_column(String(32), nullable=False, default="all")
    price_basis: Mapped[str] = mapped_column(String(16), nullable=False)
    minimum_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    maximum_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    region: Mapped[str] = mapped_column(String(8), nullable=False, default="IN")
    unit: Mapped[str] = mapped_column(String(24), nullable=False)
    gst_rate_pct: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, default=Decimal("18.00")
    )
    source_title: Mapped[str] = mapped_column(String(240), nullable=False)
    source_url: Mapped[str | None] = mapped_column(String(1000))
    source_observed_at: Mapped[date | None] = mapped_column(Date)
    reference_origin: Mapped[str] = mapped_column(
        String(24), nullable=False, default="public_source", server_default="public_source"
    )
    catalog_version: Mapped[str] = mapped_column(String(32), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )

    taxonomy: Mapped[RepairTaxonomy] = relationship()
    vehicle_catalog: Mapped[VehicleCatalog | None] = relationship()


class EvidenceBlob(Base):
    __tablename__ = "evidence_blobs"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    object_key: Mapped[str] = mapped_column(String(255), primary_key=True)
    content: Mapped[bytes] = mapped_column(
        LargeBinary().with_variant(LONGBLOB(), "mysql"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )
