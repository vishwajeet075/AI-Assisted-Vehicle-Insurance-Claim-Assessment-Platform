"""Add perceptual_hash column to claim_images for near-duplicate photo checks.

Revision ID: 0017_perceptual_image_hash
Revises: 0016_refined_repair_catalog
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0017_perceptual_image_hash"
down_revision: str | None = "0016_refined_repair_catalog"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "claim_images",
        sa.Column("perceptual_hash", sa.String(length=16), nullable=True),
    )
    op.create_index("ix_claim_images_perceptual_hash", "claim_images", ["perceptual_hash"])


def downgrade() -> None:
    op.drop_index("ix_claim_images_perceptual_hash", table_name="claim_images")
    op.drop_column("claim_images", "perceptual_hash")
