"""Create initial mock claim persistence schema.

Revision ID: 0001_initial
Revises:
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001_initial"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


TABLE_OPTIONS = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("email", sa.String(length=254), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=True),
        sa.Column("role", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        sa.UniqueConstraint("email", name="uq_users_email"),
        **TABLE_OPTIONS,
    )
    op.create_index("ix_users_role_created_at", "users", ["role", "created_at"])

    op.create_table(
        "policies",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("customer_id", sa.Integer(), nullable=False),
        sa.Column("policy_number", sa.String(length=32), nullable=False),
        sa.Column("vehicle_registration", sa.String(length=32), nullable=False),
        sa.Column("vehicle_make", sa.String(length=80), nullable=False),
        sa.Column("vehicle_model", sa.String(length=80), nullable=False),
        sa.Column("vehicle_year", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("coverage_type", sa.String(length=32), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("coverage_limit", sa.Numeric(12, 2), nullable=False),
        sa.Column("deductible", sa.Numeric(12, 2), nullable=False),
        sa.Column("zero_dep", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"], ["users.id"], name="fk_policies_customer_id_users", ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_policies"),
        sa.UniqueConstraint("policy_number", name="uq_policies_policy_number"),
        **TABLE_OPTIONS,
    )
    op.create_index("ix_policies_customer_id_status", "policies", ["customer_id", "status"])
    op.create_index("ix_policies_end_date", "policies", ["end_date"])

    op.create_table(
        "claims",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("customer_id", sa.Integer(), nullable=False),
        sa.Column("policy_id", sa.Integer(), nullable=False),
        sa.Column("claim_number", sa.String(length=40), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("incident_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"], ["users.id"], name="fk_claims_customer_id_users", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["policy_id"],
            ["policies.id"],
            name="fk_claims_policy_id_policies",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_claims"),
        sa.UniqueConstraint("claim_number", name="uq_claims_claim_number"),
        **TABLE_OPTIONS,
    )
    op.create_index("ix_claims_customer_id_created_at", "claims", ["customer_id", "created_at"])
    op.create_index("ix_claims_status_created_at", "claims", ["status", "created_at"])
    op.create_index("ix_claims_policy_id", "claims", ["policy_id"])

    op.create_table(
        "claim_images",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("claim_id", sa.Integer(), nullable=False),
        sa.Column("object_key", sa.String(length=512), nullable=False),
        sa.Column("mime_type", sa.String(length=100), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("quality_status", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["claim_id"], ["claims.id"], name="fk_claim_images_claim_id_claims", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_claim_images"),
        sa.UniqueConstraint("object_key", name="uq_claim_images_object_key"),
        **TABLE_OPTIONS,
    )
    op.create_index(
        "ix_claim_images_claim_id_created_at", "claim_images", ["claim_id", "created_at"]
    )
    op.create_index("ix_claim_images_sha256", "claim_images", ["sha256"])

    op.create_table(
        "claim_documents",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("claim_id", sa.Integer(), nullable=False),
        sa.Column("object_key", sa.String(length=512), nullable=False),
        sa.Column("document_type", sa.String(length=40), nullable=False),
        sa.Column("mime_type", sa.String(length=100), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("parse_status", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["claim_id"],
            ["claims.id"],
            name="fk_claim_documents_claim_id_claims",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_claim_documents"),
        sa.UniqueConstraint("object_key", name="uq_claim_documents_object_key"),
        **TABLE_OPTIONS,
    )
    op.create_index(
        "ix_claim_documents_claim_id_type", "claim_documents", ["claim_id", "document_type"]
    )
    op.create_index("ix_claim_documents_sha256", "claim_documents", ["sha256"])

    op.create_table(
        "claim_history",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("customer_id", sa.Integer(), nullable=False),
        sa.Column("mock_reference", sa.String(length=40), nullable=False),
        sa.Column("claim_date", sa.Date(), nullable=False),
        sa.Column("claim_type", sa.String(length=40), nullable=False),
        sa.Column("reported_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("outcome", sa.String(length=32), nullable=False),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["users.id"],
            name="fk_claim_history_customer_id_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_claim_history"),
        sa.UniqueConstraint("mock_reference", name="uq_claim_history_mock_reference"),
        **TABLE_OPTIONS,
    )
    op.create_index(
        "ix_claim_history_customer_date", "claim_history", ["customer_id", "claim_date"]
    )

    op.create_table(
        "repair_cost_master",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("part_key", sa.String(length=64), nullable=False),
        sa.Column("unit_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("fixture_version", sa.String(length=32), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_repair_cost_master"),
        sa.UniqueConstraint("part_key", name="uq_repair_cost_master_part_key"),
        **TABLE_OPTIONS,
    )
    op.create_index(
        "ix_repair_cost_master_active_version",
        "repair_cost_master",
        ["active", "fixture_version"],
    )


def downgrade() -> None:
    op.drop_index("ix_repair_cost_master_active_version", table_name="repair_cost_master")
    op.drop_table("repair_cost_master")
    op.drop_index("ix_claim_history_customer_date", table_name="claim_history")
    op.drop_table("claim_history")
    op.drop_index("ix_claim_documents_sha256", table_name="claim_documents")
    op.drop_index("ix_claim_documents_claim_id_type", table_name="claim_documents")
    op.drop_table("claim_documents")
    op.drop_index("ix_claim_images_sha256", table_name="claim_images")
    op.drop_index("ix_claim_images_claim_id_created_at", table_name="claim_images")
    op.drop_table("claim_images")
    op.drop_index("ix_claims_policy_id", table_name="claims")
    op.drop_index("ix_claims_status_created_at", table_name="claims")
    op.drop_index("ix_claims_customer_id_created_at", table_name="claims")
    op.drop_table("claims")
    op.drop_index("ix_policies_end_date", table_name="policies")
    op.drop_index("ix_policies_customer_id_status", table_name="policies")
    op.drop_table("policies")
    op.drop_index("ix_users_role_created_at", table_name="users")
    op.drop_table("users")
