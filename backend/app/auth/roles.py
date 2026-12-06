from enum import StrEnum


class Role(StrEnum):
    CUSTOMER = "customer"
    CLAIMS_OFFICER = "claims_officer"
    FRAUD_INVESTIGATOR = "fraud_investigator"
    ADMIN = "admin"
