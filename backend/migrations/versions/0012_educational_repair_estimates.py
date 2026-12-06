"""Support clearly labeled illustrative repair-price fixtures.

Revision ID: 0012_educational_repair_estimates
Revises: 0011_repair_price_references
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012_educational_repair_estimates"
down_revision: str | None = "0011_repair_price_references"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "repair_price_references",
        sa.Column(
            "reference_origin",
            sa.String(length=24),
            nullable=False,
            server_default="public_source",
        ),
    )
    op.alter_column(
        "repair_price_references",
        "source_url",
        existing_type=sa.String(length=1000),
        nullable=True,
    )
    op.alter_column(
        "repair_price_references",
        "source_observed_at",
        existing_type=sa.Date(),
        nullable=True,
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            "DELETE FROM repair_price_references "
            "WHERE reference_origin = 'educational_fixture'"
        )
    )
    op.alter_column(
        "repair_price_references",
        "source_url",
        existing_type=sa.String(length=1000),
        nullable=False,
    )
    op.alter_column(
        "repair_price_references",
        "source_observed_at",
        existing_type=sa.Date(),
        nullable=False,
    )
    op.drop_column("repair_price_references", "reference_origin")
