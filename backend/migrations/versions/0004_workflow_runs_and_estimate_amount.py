"""Persist demo estimate amount and workflow run metadata.

Revision ID: 0004_workflow_runs_and_estimate_amount
Revises: 0003_evidence_size_bytes
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_workflow_runs_and_estimate_amount"
down_revision: str | None = "0003_evidence_size_bytes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "claims",
        sa.Column("reported_repair_amount", sa.Numeric(12, 2), nullable=True),
    )
    op.create_table(
        "workflow_runs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("run_id", sa.String(length=36), nullable=False),
        sa.Column("claim_id", sa.Integer(), nullable=False),
        sa.Column("thread_id", sa.String(length=64), nullable=False),
        sa.Column("graph_version", sa.String(length=32), nullable=False),
        sa.Column("state_schema_version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("route", sa.String(length=40), nullable=True),
        sa.Column("fraud_score", sa.Integer(), nullable=True),
        sa.Column("recommended_payout", sa.Numeric(12, 2), nullable=True),
        sa.Column("route_reasons", sa.JSON(), nullable=True),
        sa.Column("error_code", sa.String(length=100), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.current_timestamp(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.current_timestamp(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["claim_id"], ["claims.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("run_id"),
        sa.UniqueConstraint("thread_id"),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_workflow_runs_claim_created_at",
        "workflow_runs",
        ["claim_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_workflow_runs_claim_created_at", table_name="workflow_runs")
    op.drop_table("workflow_runs")
    op.drop_column("claims", "reported_repair_amount")
