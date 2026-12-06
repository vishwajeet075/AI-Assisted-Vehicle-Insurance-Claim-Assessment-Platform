import argparse
import asyncio
from getpass import getpass

from pydantic import EmailStr, TypeAdapter, ValidationError

from app.auth.passwords import hash_password
from app.auth.roles import Role
from app.db.models import User
from app.db.session import dispose_database_engine, get_session_factory
from app.repositories.users import UserRepository


async def create_privileged_user(email: str, role: Role, password: str) -> None:
    session_factory = get_session_factory()
    async with session_factory() as session:
        if await UserRepository(session).get_by_email(email) is not None:
            raise ValueError(f"An account with email {email} already exists.")
        session.add(
            User(
                email=email,
                password_hash=hash_password(password),
                role=role.value,
                is_active=True,
            )
        )
        await session.commit()


async def _run(email: str, role: Role, password: str) -> None:
    try:
        await create_privileged_user(email, role, password)
    finally:
        await dispose_database_engine()


def main() -> None:
    parser = argparse.ArgumentParser(description="Create a local demo account.")
    parser.add_argument("--email", required=True)
    parser.add_argument(
        "--role",
        required=True,
        choices=[Role.CLAIMS_OFFICER.value, Role.FRAUD_INVESTIGATOR.value, Role.ADMIN.value],
    )
    args = parser.parse_args()

    try:
        email = str(TypeAdapter(EmailStr).validate_python(args.email))
    except ValidationError as error:
        parser.error(f"Invalid email address: {error}")
    password = getpass("Password (minimum 12 characters): ")
    confirmation = getpass("Confirm password: ")
    if len(password) < 12:
        parser.error("Password must contain at least 12 characters.")
    if password != confirmation:
        parser.error("Passwords do not match.")

    role = Role(args.role)
    asyncio.run(_run(email, role, password))
    print(f"Created {role.value} account for {email}.")

if __name__ == "__main__":
    main()
