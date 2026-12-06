"""Store evidence baseline for customer resubmission requests.

Revision ID: 0008_review_evidence_snapshot
Revises: 0007_fraud_review_handoff
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008_review_evidence_snapshot"
down_revision: str | None = "0007_fraud_review_handoff"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "claim_reviews",
        sa.Column("evidence_snapshot", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("claim_reviews", "evidence_snapshot")
