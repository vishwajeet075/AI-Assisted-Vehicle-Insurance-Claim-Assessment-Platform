"""Persist workflow agent, estimate, fraud, settlement, and review results.

Revision ID: 0005_workflow_audit_results
Revises: 0004_workflow_runs_and_estimate_amount
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_workflow_audit_results"
down_revision: str | None = "0004_workflow_runs_and_estimate_amount"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "agent_execution_logs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("workflow_run_id", sa.String(length=36), nullable=False),
        sa.Column("node_name", sa.String(length=80), nullable=False),
        sa.Column("agent_name", sa.String(length=80), nullable=False),
        sa.Column("model_name", sa.String(length=160), nullable=False),
        sa.Column("prompt_version", sa.String(length=40), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("error_code", sa.String(length=100), nullable=True),
        sa.Column("retryable", sa.Boolean(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.current_timestamp(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["workflow_run_id"], ["workflow_runs.run_id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_agent_execution_logs_run_created",
        "agent_execution_logs",
        ["workflow_run_id", "started_at"],
    )
    op.create_index(
        "ix_agent_execution_logs_node_status",
        "agent_execution_logs",
        ["node_name", "status"],
    )
    op.create_index(
        "uq_agent_execution_logs_run_node_attempt",
        "agent_execution_logs",
        ["workflow_run_id", "node_name", "attempt_number"],
        unique=True,
    )

    op.create_table(
        "estimate_extractions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("workflow_run_id", sa.String(length=36), nullable=False),
        sa.Column("source_document_id", sa.Integer(), nullable=True),
        sa.Column("extraction_method", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=True),
        sa.Column("garage_name", sa.String(length=160), nullable=True),
        sa.Column("reported_total", sa.Numeric(12, 2), nullable=True),
        sa.Column("extracted_total", sa.Numeric(12, 2), nullable=True),
        sa.Column("confidence", sa.Numeric(5, 4), nullable=True),
        sa.Column("error_code", sa.String(length=100), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.current_timestamp(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["source_document_id"], ["claim_documents.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["workflow_run_id"], ["workflow_runs.run_id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("workflow_run_id"),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_estimate_extractions_document",
        "estimate_extractions",
        ["source_document_id"],
    )

    op.create_table(
        "estimate_extraction_items",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("estimate_extraction_id", sa.Integer(), nullable=False),
        sa.Column("line_number", sa.Integer(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.Column("normalized_part_key", sa.String(length=64), nullable=True),
        sa.Column("quantity", sa.Numeric(10, 3), nullable=True),
        sa.Column("unit_amount", sa.Numeric(12, 2), nullable=True),
        sa.Column("line_total", sa.Numeric(12, 2), nullable=False),
        sa.Column("confidence", sa.Numeric(5, 4), nullable=True),
        sa.Column("source_page", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(
            ["estimate_extraction_id"],
            ["estimate_extractions.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "uq_estimate_extraction_items_line_number",
        "estimate_extraction_items",
        ["estimate_extraction_id", "line_number"],
        unique=True,
    )

    op.create_table(
        "estimate_validations",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("workflow_run_id", sa.String(length=36), nullable=False),
        sa.Column("estimate_extraction_id", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("expected_amount", sa.Numeric(12, 2), nullable=True),
        sa.Column("reported_amount", sa.Numeric(12, 2), nullable=True),
        sa.Column("variance_score", sa.Numeric(6, 2), nullable=True),
        sa.Column("repair_cost_version", sa.String(length=32), nullable=True),
        sa.Column("unpriced_parts", sa.JSON(), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("error_code", sa.String(length=100), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.current_timestamp(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["estimate_extraction_id"], ["estimate_extractions.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["workflow_run_id"], ["workflow_runs.run_id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("workflow_run_id"),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
    )

    op.create_table(
        "fraud_assessments",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("workflow_run_id", sa.String(length=36), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("score", sa.Integer(), nullable=True),
        sa.Column("category", sa.String(length=16), nullable=True),
        sa.Column("feature_scores", sa.JSON(), nullable=True),
        sa.Column("anomaly_indicators", sa.JSON(), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("error_code", sa.String(length=100), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.current_timestamp(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["workflow_run_id"], ["workflow_runs.run_id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("workflow_run_id"),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_fraud_assessments_category_score",
        "fraud_assessments",
        ["category", "score"],
    )

    op.create_table(
        "settlement_results",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("workflow_run_id", sa.String(length=36), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("expected_cost", sa.Numeric(12, 2), nullable=True),
        sa.Column("reported_amount", sa.Numeric(12, 2), nullable=True),
        sa.Column("approved_amount", sa.Numeric(12, 2), nullable=True),
        sa.Column("coverage_limit", sa.Numeric(12, 2), nullable=True),
        sa.Column("deductible", sa.Numeric(12, 2), nullable=True),
        sa.Column("recommended_payout", sa.Numeric(12, 2), nullable=True),
        sa.Column("rule_version", sa.String(length=40), nullable=True),
        sa.Column("error_code", sa.String(length=100), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.current_timestamp(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["workflow_run_id"], ["workflow_runs.run_id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("workflow_run_id"),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
    )

    op.create_table(
        "claim_reviews",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("workflow_run_id", sa.String(length=36), nullable=False),
        sa.Column("reviewer_id", sa.Integer(), nullable=False),
        sa.Column("recommended_route", sa.String(length=40), nullable=False),
        sa.Column("decision", sa.String(length=32), nullable=False),
        sa.Column("comment", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.current_timestamp(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["reviewer_id"], ["users.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["workflow_run_id"], ["workflow_runs.run_id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("workflow_run_id"),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_claim_reviews_run_created",
        "claim_reviews",
        ["workflow_run_id", "created_at"],
    )
    op.create_index(
        "ix_claim_reviews_reviewer_created",
        "claim_reviews",
        ["reviewer_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_claim_reviews_reviewer_created", table_name="claim_reviews")
    op.drop_index("ix_claim_reviews_run_created", table_name="claim_reviews")
    op.drop_table("claim_reviews")
    op.drop_table("settlement_results")
    op.drop_index(
        "ix_fraud_assessments_category_score", table_name="fraud_assessments"
    )
    op.drop_table("fraud_assessments")
    op.drop_table("estimate_validations")
    op.drop_index(
        "uq_estimate_extraction_items_line_number",
        table_name="estimate_extraction_items",
    )
    op.drop_table("estimate_extraction_items")
    op.drop_index("ix_estimate_extractions_document", table_name="estimate_extractions")
    op.drop_table("estimate_extractions")
    op.drop_index(
        "uq_agent_execution_logs_run_node_attempt", table_name="agent_execution_logs"
    )
    op.drop_index("ix_agent_execution_logs_node_status", table_name="agent_execution_logs")
    op.drop_index("ix_agent_execution_logs_run_created", table_name="agent_execution_logs")
    op.drop_table("agent_execution_logs")
