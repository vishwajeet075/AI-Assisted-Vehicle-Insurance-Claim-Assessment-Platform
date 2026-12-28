from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.ownership import (
    PolicyOwnershipVerificationUnavailableError,
    PolicyOwnershipVerifier,
)
from app.auth.passwords import hash_password, verify_password
from app.auth.roles import Role
from app.auth.schemas import ConfirmedPolicyFacts
from app.db.models import Policy, User
from app.policies.service import (
    PolicyAlreadyRegisteredError,
    prepare_confirmed_policy,
)
from app.policies.service import (
    PolicyConfirmationError as PolicyConfirmationError,
)
from app.repositories.users import UserRepository


class EmailAlreadyRegisteredError(Exception):
    pass


class AuthService:
    def __init__(
        self,
        session: AsyncSession,
        policy_ownership_verifier: PolicyOwnershipVerifier | None = None,
        *,
        allow_customer_confirmed_policy_demo: bool = False,
    ) -> None:
        self._session = session
        self._users = UserRepository(session)
        self._policy_ownership_verifier = policy_ownership_verifier
        self._allow_customer_confirmed_policy_demo = allow_customer_confirmed_policy_demo

    async def register_customer(
        self,
        email: str,
        password: str,
        policy_document_id: int,
        confirmed_policy: ConfirmedPolicyFacts,
    ) -> User:
        if (
            self._policy_ownership_verifier is None
            and not self._allow_customer_confirmed_policy_demo
        ):
            raise PolicyOwnershipVerificationUnavailableError
        if await self._users.get_by_email(email) is not None:
            raise EmailAlreadyRegisteredError

        document, policy = await prepare_confirmed_policy(
            session=self._session,
            registrant_email=email,
            policy_document_id=policy_document_id,
            confirmed_policy=confirmed_policy,
            policy_ownership_verifier=self._policy_ownership_verifier,
            allow_customer_confirmed_policy_demo=self._allow_customer_confirmed_policy_demo,
            customer_id=None,
        )

        user = User(
            email=email,
            password_hash=hash_password(password),
            role=Role.CUSTOMER.value,
            is_active=True,
        )
        self._session.add(user)
        try:
            await self._session.flush()
            document.customer_id = user.id
            policy.customer_id = user.id
            self._session.add(policy)
            await self._session.commit()
        except IntegrityError as error:
            await self._session.rollback()
            if await self._users.get_by_email(email) is not None:
                raise EmailAlreadyRegisteredError from error
            existing_policy = await self._session.scalar(
                select(Policy).where(Policy.policy_number == policy.policy_number)
            )
            if existing_policy is not None:
                raise PolicyAlreadyRegisteredError from error
            raise
        await self._session.refresh(user)
        return user

    async def authenticate(self, email: str, password: str) -> User | None:
        user = await self._users.get_by_email(email)
        if user is None or not user.is_active:
            return None
        if not verify_password(password, user.password_hash):
            return None
        return user

    async def get_active_user(self, user_id: int) -> User | None:
        user = await self._users.get_by_id(user_id)
        if user is None or not user.is_active:
            return None
        return user
