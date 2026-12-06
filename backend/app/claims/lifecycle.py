from app.claims.schemas import ClaimStatus


class ClaimLifecycleTransitionError(ValueError):
    pass


_ALLOWED_TRANSITIONS = {
    ClaimStatus.DRAFT: {ClaimStatus.PROCESSING},
    ClaimStatus.SUBMITTED: {
        ClaimStatus.PROCESSING,
        ClaimStatus.UNDER_REVIEW,
        ClaimStatus.ACTION_REQUIRED,
        ClaimStatus.APPROVED,
        ClaimStatus.REJECTED,
    },
    ClaimStatus.PROCESSING: {
        ClaimStatus.PROCESSING,
        ClaimStatus.UNDER_REVIEW,
        ClaimStatus.ACTION_REQUIRED,
        ClaimStatus.APPROVED,
        ClaimStatus.REJECTED,
    },
    ClaimStatus.UNDER_REVIEW: {
        ClaimStatus.PROCESSING,
        ClaimStatus.UNDER_REVIEW,
        ClaimStatus.ACTION_REQUIRED,
        ClaimStatus.APPROVED,
        ClaimStatus.REJECTED,
        ClaimStatus.FRAUD_CONFIRMED,
    },
    ClaimStatus.ACTION_REQUIRED: {
        ClaimStatus.PROCESSING,
        ClaimStatus.UNDER_REVIEW,
        ClaimStatus.ACTION_REQUIRED,
        ClaimStatus.REJECTED,
    },
    ClaimStatus.APPROVED: {ClaimStatus.APPROVED},
    ClaimStatus.REJECTED: {ClaimStatus.REJECTED},
    ClaimStatus.FRAUD_CONFIRMED: {ClaimStatus.FRAUD_CONFIRMED},
}


def transition_claim_status(current: str, target: ClaimStatus) -> ClaimStatus:
    try:
        current_status = ClaimStatus(current)
    except ValueError as error:
        raise ClaimLifecycleTransitionError(
            f"Unknown current claim status: {current}."
        ) from error
    if target not in _ALLOWED_TRANSITIONS[current_status]:
        raise ClaimLifecycleTransitionError(
            f"Claim status cannot transition from {current_status.value} "
            f"to {target.value}."
        )
    return target


def claim_status_for_workflow(
    workflow_status: str,
    *,
    settlement_succeeded: bool,
) -> ClaimStatus:
    if workflow_status == "running":
        return ClaimStatus.PROCESSING
    if workflow_status == "review_required":
        return ClaimStatus.UNDER_REVIEW
    if workflow_status == "needs_input":
        return ClaimStatus.ACTION_REQUIRED
    if workflow_status == "closed":
        return ClaimStatus.REJECTED
    if workflow_status == "fraud_confirmed":
        return ClaimStatus.FRAUD_CONFIRMED
    if workflow_status == "completed":
        return (
            ClaimStatus.APPROVED
            if settlement_succeeded
            else ClaimStatus.UNDER_REVIEW
        )
    if workflow_status in {"failed", "failed_validation"}:
        return ClaimStatus.UNDER_REVIEW
    raise ValueError(f"Unknown workflow status: {workflow_status}.")
