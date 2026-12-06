"""Add uploaded policy documents and extracted policy metadata.

Revision ID: 0014_policy_pdf_extraction
Revises: 0013_claim_journey_events
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014_policy_pdf_extraction"
down_revision: str | None = "0013_claim_journey_events"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "policy_documents",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("customer_id", sa.Integer(), nullable=True),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("mime_type", sa.String(length=100), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("object_key", sa.String(length=255), nullable=False),
        sa.Column("page_count", sa.Integer(), nullable=True),
        sa.Column("parse_status", sa.String(length=32), nullable=False),
        sa.Column("extraction_status", sa.String(length=32), nullable=False),
        sa.Column(
            "extraction_confidence",
            sa.Numeric(precision=5, scale=4),
            nullable=True,
        ),
        sa.Column("model_name", sa.String(length=100), nullable=True),
        sa.Column("prompt_version", sa.String(length=32), nullable=True),
        sa.Column("extracted_json", sa.JSON(), nullable=True),
        sa.Column("error_code", sa.String(length=100), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.current_timestamp(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["customer_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_policy_documents_customer_created",
        "policy_documents",
        ["customer_id", "created_at"],
    )
    op.create_index(
        "ix_policy_documents_sha256",
        "policy_documents",
        ["sha256"],
    )

    op.add_column("policies", sa.Column("insurer_name", sa.String(length=160), nullable=True))
    op.add_column("policies", sa.Column("insured_name", sa.String(length=160), nullable=True))
    op.add_column("policies", sa.Column("variant", sa.String(length=80), nullable=True))
    op.add_column("policies", sa.Column("fuel_type", sa.String(length=40), nullable=True))
    op.add_column(
        "policies",
        sa.Column("insured_declared_value", sa.Numeric(12, 2), nullable=True),
    )
    op.add_column(
        "policies",
        sa.Column("ncb_percentage", sa.Numeric(5, 2), nullable=True),
    )
    op.add_column("policies", sa.Column("extras_json", sa.JSON(), nullable=True))
    op.add_column("policies", sa.Column("source_document_id", sa.Integer(), nullable=True))
    op.add_column("policies", sa.Column("extraction_status", sa.String(length=32), nullable=True))
    op.add_column(
        "policies",
        sa.Column("extraction_confidence", sa.Numeric(5, 4), nullable=True),
    )
    op.add_column(
        "policies",
        sa.Column("verification_status", sa.String(length=32), nullable=True),
    )
    op.create_foreign_key(
        "fk_policies_source_document_id",
        "policies",
        "policy_documents",
        ["source_document_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_policies_source_document_id",
        "policies",
        type_="foreignkey",
    )
    for column in (
        "verification_status",
        "extraction_confidence",
        "extraction_status",
        "source_document_id",
        "extras_json",
        "ncb_percentage",
        "insured_declared_value",
        "fuel_type",
        "variant",
        "insured_name",
        "insurer_name",
    ):
        op.drop_column("policies", column)
    op.drop_index("ix_policy_documents_sha256", table_name="policy_documents")
    op.drop_index(
        "ix_policy_documents_customer_created",
        table_name="policy_documents",
    )
    op.drop_table("policy_documents")
