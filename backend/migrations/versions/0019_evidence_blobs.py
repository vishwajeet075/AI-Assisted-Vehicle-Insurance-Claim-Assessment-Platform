"""Add evidence_blobs table for persistent database-backed evidence storage.

Revision ID: 0019_evidence_blobs
Revises: 0018_evidence_forensics
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.mysql import LONGBLOB

revision: str = "0019_evidence_blobs"
down_revision: str | None = "0018_evidence_forensics"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "evidence_blobs",
        sa.Column("object_key", sa.String(length=255), nullable=False),
        sa.Column(
            "content",
            sa.LargeBinary().with_variant(LONGBLOB(), "mysql"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("object_key"),
        mysql_charset="utf8mb4",
        mysql_engine="InnoDB",
    )


def downgrade() -> None:
    op.drop_table("evidence_blobs")
