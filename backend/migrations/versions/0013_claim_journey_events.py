"""Persist customer-safe claim journey milestones.

Revision ID: 0013_claim_journey_events
Revises: 0012_educational_repair_estimates
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013_claim_journey_events"
down_revision: str | None = "0012_educational_repair_estimates"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "claim_timeline_events",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("claim_id", sa.Integer(), nullable=False),
        sa.Column("workflow_run_id", sa.String(length=36), nullable=True),
        sa.Column("event_key", sa.String(length=180), nullable=False),
        sa.Column("event_type", sa.String(length=48), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.current_timestamp(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["claim_id"], ["claims.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["workflow_run_id"],
            ["workflow_runs.run_id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("event_key", name="uq_claim_timeline_event_key"),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_claim_timeline_claim_created",
        "claim_timeline_events",
        ["claim_id", "created_at", "id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_claim_timeline_claim_created",
        table_name="claim_timeline_events",
    )
    op.drop_table("claim_timeline_events")
