"""Add forensics_metadata JSON columns to claim_images and claim_documents.

Revision ID: 0018_evidence_forensics
Revises: 0017_perceptual_image_hash
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018_evidence_forensics"
down_revision: str | None = "0017_perceptual_image_hash"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "claim_images",
        sa.Column("forensics_metadata", sa.JSON(), nullable=True),
    )
    op.add_column(
        "claim_documents",
        sa.Column("forensics_metadata", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("claim_documents", "forensics_metadata")
    op.drop_column("claim_images", "forensics_metadata")
