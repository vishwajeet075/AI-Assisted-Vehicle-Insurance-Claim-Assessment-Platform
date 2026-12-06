"""Add source-backed vehicle and operation price references.

Revision ID: 0011_repair_price_references
Revises: 0010_staff_review_summary
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011_repair_price_references"
down_revision: str | None = "0010_staff_review_summary"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "repair_price_references",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("reference_key", sa.String(length=240), nullable=False),
        sa.Column("scope_type", sa.String(length=16), nullable=False),
        sa.Column("scope_key", sa.String(length=64), nullable=False),
        sa.Column("make", sa.String(length=80), nullable=True),
        sa.Column("model", sa.String(length=80), nullable=True),
        sa.Column("model_year", sa.Integer(), nullable=True),
        sa.Column("vehicle_class", sa.String(length=32), nullable=True),
        sa.Column("price_basis", sa.String(length=16), nullable=False),
        sa.Column("minimum_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("maximum_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("region", sa.String(length=8), nullable=False),
        sa.Column("unit", sa.String(length=24), nullable=False),
        sa.Column("source_title", sa.String(length=240), nullable=False),
        sa.Column("source_url", sa.String(length=1000), nullable=False),
        sa.Column("source_observed_at", sa.Date(), nullable=False),
        sa.Column("fixture_version", sa.String(length=32), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("reference_key"),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_repair_price_references_lookup",
        "repair_price_references",
        [
            "active",
            "scope_type",
            "scope_key",
            "make",
            "model",
            "model_year",
            "vehicle_class",
        ],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_repair_price_references_lookup",
        table_name="repair_price_references",
    )
    op.drop_table("repair_price_references")
