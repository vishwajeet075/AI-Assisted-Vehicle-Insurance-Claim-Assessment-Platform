"""Support ordered fraud and claims-officer review decisions.

Revision ID: 0007_fraud_review_handoff
Revises: 0006_claim_lifecycle_status
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_fraud_review_handoff"
down_revision: str | None = "0006_claim_lifecycle_status"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(
        "uq_claim_reviews_workflow_run_id",
        "claim_reviews",
        type_="unique",
    )
    op.add_column(
        "claim_reviews",
        sa.Column(
            "reviewer_role",
            sa.String(length=32),
            server_default="unknown",
            nullable=False,
        ),
    )
    op.add_column(
        "claim_reviews",
        sa.Column(
            "review_sequence",
            sa.Integer(),
            server_default="1",
            nullable=False,
        ),
    )
    op.create_unique_constraint(
        "uq_claim_reviews_run_sequence",
        "claim_reviews",
        ["workflow_run_id", "review_sequence"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_claim_reviews_run_sequence",
        "claim_reviews",
        type_="unique",
    )
    op.drop_column("claim_reviews", "review_sequence")
    op.drop_column("claim_reviews", "reviewer_role")
    op.create_unique_constraint(
        "uq_claim_reviews_workflow_run_id",
        "claim_reviews",
        ["workflow_run_id"],
    )
