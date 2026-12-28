"""Add normalized vehicle_catalog, repair_taxonomy, and catalog_price_entries tables.

Revision ID: 0016_refined_repair_catalog
Revises: 0015_policy_extraction_method
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0016_refined_repair_catalog"
down_revision: str | None = "0015_policy_extraction_method"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "vehicle_catalog",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("make", sa.String(length=80), nullable=False),
        sa.Column("model", sa.String(length=80), nullable=False),
        sa.Column("year_from", sa.Integer(), nullable=False),
        sa.Column("year_to", sa.Integer(), nullable=False),
        sa.Column("vehicle_class", sa.String(length=32), nullable=False),
        sa.Column("segment", sa.String(length=32), nullable=False, server_default="mass"),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.current_timestamp(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "make", "model", "year_from", "year_to", name="uq_vehicle_catalog_range"
        ),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
    )
    op.create_index("ix_vehicle_catalog_lookup", "vehicle_catalog", ["active", "make", "model"])

    op.create_table(
        "repair_taxonomy",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("scope_type", sa.String(length=16), nullable=False),
        sa.Column("scope_key", sa.String(length=64), nullable=False),
        sa.Column("display_name", sa.String(length=120), nullable=False),
        sa.Column("material_type", sa.String(length=32), nullable=False),
        sa.Column(
            "default_depreciation_pct",
            sa.Numeric(precision=5, scale=2),
            nullable=False,
            server_default="0.00",
        ),
        sa.Column("is_consumable", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("synonyms_json", sa.JSON(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.current_timestamp(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("scope_key"),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_repair_taxonomy_scope",
        "repair_taxonomy",
        ["active", "scope_type", "scope_key"],
    )

    op.create_table(
        "catalog_price_entries",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("entry_key", sa.String(length=240), nullable=False),
        sa.Column("taxonomy_id", sa.Integer(), nullable=False),
        sa.Column("vehicle_catalog_id", sa.Integer(), nullable=True),
        sa.Column("vehicle_class", sa.String(length=32), nullable=True),
        sa.Column("variant_scope", sa.String(length=32), nullable=False, server_default="all"),
        sa.Column("price_basis", sa.String(length=16), nullable=False),
        sa.Column("minimum_amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("maximum_amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="INR"),
        sa.Column("region", sa.String(length=8), nullable=False, server_default="IN"),
        sa.Column("unit", sa.String(length=24), nullable=False),
        sa.Column(
            "gst_rate_pct",
            sa.Numeric(precision=5, scale=2),
            nullable=False,
            server_default="18.00",
        ),
        sa.Column("source_title", sa.String(length=240), nullable=False),
        sa.Column("source_url", sa.String(length=1000), nullable=True),
        sa.Column("source_observed_at", sa.Date(), nullable=True),
        sa.Column(
            "reference_origin",
            sa.String(length=24),
            nullable=False,
            server_default="public_source",
        ),
        sa.Column("catalog_version", sa.String(length=32), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.current_timestamp(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["taxonomy_id"], ["repair_taxonomy.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["vehicle_catalog_id"], ["vehicle_catalog.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("entry_key"),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_catalog_price_entries_lookup",
        "catalog_price_entries",
        ["active", "taxonomy_id", "vehicle_catalog_id", "vehicle_class"],
    )


def downgrade() -> None:
    op.drop_index("ix_catalog_price_entries_lookup", table_name="catalog_price_entries")
    op.drop_table("catalog_price_entries")
    op.drop_index("ix_repair_taxonomy_scope", table_name="repair_taxonomy")
    op.drop_table("repair_taxonomy")
    op.drop_index("ix_vehicle_catalog_lookup", table_name="vehicle_catalog")
    op.drop_table("vehicle_catalog")
