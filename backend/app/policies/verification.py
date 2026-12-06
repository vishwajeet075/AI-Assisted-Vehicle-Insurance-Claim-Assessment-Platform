INDEPENDENTLY_VERIFIED_POLICY_STATUS = "independently_verified"


def is_independently_verified_policy(status: str | None) -> bool:
    return status == INDEPENDENTLY_VERIFIED_POLICY_STATUS
