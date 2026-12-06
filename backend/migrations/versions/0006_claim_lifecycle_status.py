"""Backfill customer-facing claim lifecycle statuses from workflow runs.

Revision ID: 0006_claim_lifecycle_status
Revises: 0005_workflow_audit_results
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0006_claim_lifecycle_status"
down_revision: str | None = "0005_workflow_audit_results"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE claims
        SET status = CASE (
            SELECT workflow_runs.status
            FROM workflow_runs
            WHERE workflow_runs.claim_id = claims.id
            ORDER BY workflow_runs.created_at DESC, workflow_runs.id DESC
            LIMIT 1
        )
            WHEN 'completed' THEN CASE
                WHEN EXISTS (
                    SELECT 1
                    FROM workflow_runs AS latest_run
                    JOIN settlement_results
                      ON settlement_results.workflow_run_id = latest_run.run_id
                    WHERE latest_run.claim_id = claims.id
                      AND latest_run.status = 'completed'
                      AND settlement_results.status = 'succeeded'
                      AND latest_run.id = (
                          SELECT workflow_runs.id
                          FROM workflow_runs
                          WHERE workflow_runs.claim_id = claims.id
                          ORDER BY workflow_runs.created_at DESC, workflow_runs.id DESC
                          LIMIT 1
                      )
                ) THEN 'approved'
                ELSE 'under_review'
            END
            WHEN 'review_required' THEN 'under_review'
            WHEN 'needs_input' THEN 'action_required'
            WHEN 'closed' THEN 'rejected'
            WHEN 'running' THEN 'processing'
            WHEN 'failed' THEN 'under_review'
            WHEN 'failed_validation' THEN 'under_review'
            ELSE 'processing'
        END
        WHERE claims.status = 'submitted'
        """
    )


def downgrade() -> None:
    op.execute(
        """
        UPDATE claims
        SET status = 'submitted'
        WHERE status IN (
            'processing',
            'under_review',
            'action_required',
            'approved',
            'rejected',
            'fraud_confirmed'
        )
        """
    )
