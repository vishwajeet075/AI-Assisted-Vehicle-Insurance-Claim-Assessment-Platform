"""Persist a staff-only assessment summary for claim review.

Revision ID: 0010_staff_review_summary
Revises: 0009_market_repair_estimates
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010_staff_review_summary"
down_revision: str | None = "0009_market_repair_estimates"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "workflow_runs",
        sa.Column("assessment_summary", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("workflow_runs", "assessment_summary")
