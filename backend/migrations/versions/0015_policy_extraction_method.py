"""Record whether policy facts came from text or visual OCR fallback.

Revision ID: 0015_policy_extraction_method
Revises: 0014_policy_pdf_extraction
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0015_policy_extraction_method"
down_revision: str | None = "0014_policy_pdf_extraction"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "policy_documents",
        sa.Column("extraction_method", sa.String(length=24), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("policy_documents", "extraction_method")
