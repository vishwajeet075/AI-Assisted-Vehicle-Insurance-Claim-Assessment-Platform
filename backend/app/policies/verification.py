INDEPENDENTLY_VERIFIED_POLICY_STATUS = "independently_verified"
CUSTOMER_CONFIRMED_POLICY_STATUS = "customer_confirmed"


def is_independently_verified_policy(status: str | None) -> bool:
    return status == INDEPENDENTLY_VERIFIED_POLICY_STATUS
