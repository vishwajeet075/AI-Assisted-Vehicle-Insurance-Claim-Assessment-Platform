"""Persist uploaded evidence file sizes.

Revision ID: 0003_evidence_size_bytes
Revises: 0002_user_active
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_evidence_size_bytes"
down_revision: str | None = "0002_user_active"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "claim_images",
        sa.Column("size_bytes", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "claim_documents",
        sa.Column("size_bytes", sa.Integer(), server_default="0", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("claim_documents", "size_bytes")
    op.drop_column("claim_images", "size_bytes")
