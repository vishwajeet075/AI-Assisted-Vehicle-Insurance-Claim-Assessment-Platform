"""Persist sourced vehicle-specific market repair ranges.

Revision ID: 0009_market_repair_estimates
Revises: 0008_review_evidence_snapshot
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009_market_repair_estimates"
down_revision: str | None = "0008_review_evidence_snapshot"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "estimate_validations",
        sa.Column("expected_min_amount", sa.Numeric(12, 2), nullable=True),
    )
    op.add_column(
        "estimate_validations",
        sa.Column("expected_max_amount", sa.Numeric(12, 2), nullable=True),
    )
    op.add_column(
        "estimate_validations",
        sa.Column("market_research_status", sa.String(length=24), nullable=True),
    )
    op.add_column(
        "estimate_validations",
        sa.Column("market_range_position", sa.String(length=16), nullable=True),
    )
    op.add_column(
        "estimate_validations",
        sa.Column("market_evidence_coverage", sa.Numeric(5, 4), nullable=True),
    )
    op.add_column(
        "estimate_validations",
        sa.Column("market_cost_breakdown", sa.JSON(), nullable=True),
    )
    op.add_column(
        "estimate_validations",
        sa.Column("market_sources", sa.JSON(), nullable=True),
    )
    op.add_column(
        "estimate_validations",
        sa.Column("market_notes", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("estimate_validations", "market_notes")
    op.drop_column("estimate_validations", "market_sources")
    op.drop_column("estimate_validations", "market_cost_breakdown")
    op.drop_column("estimate_validations", "market_evidence_coverage")
    op.drop_column("estimate_validations", "market_range_position")
    op.drop_column("estimate_validations", "market_research_status")
    op.drop_column("estimate_validations", "expected_max_amount")
    op.drop_column("estimate_validations", "expected_min_amount")
