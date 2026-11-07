"""Operator CLI: set a new password for one user who is locked out.

There is no self-service password reset yet, so an operator resets it by hand
after confirming the person's identity through the support channel.

Run from backend/ against the database configured in the environment:

    python -m scripts.reset_user_password user@example.com

The new password is read with a hidden prompt (asked twice), or from the
RESET_USER_PASSWORD environment variable for non-interactive use. The script
never prints or logs the password.

It changes only the password. Role, plan, status and every other field stay as
they were. It also bumps the user's token_version, which invalidates every
access token already issued, and revokes all of the user's refresh tokens, so
every device is signed out.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import os
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi import HTTPException  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker  # noqa: E402

from app.core.security import hash_password  # noqa: E402
from app.database.session import AsyncSessionLocal  # noqa: E402
from app.models.user import User  # noqa: E402
from app.services.auth_service import (  # noqa: E402
    normalize_email,
    revoke_all_user_tokens,
    validate_password_strength,
)

PASSWORD_ENV_VAR = "RESET_USER_PASSWORD"


class PasswordResetError(Exception):
    """A reset that cannot go ahead. The message never contains the password."""


@dataclass(frozen=True)
class PasswordResetResult:
    email: str
    token_version: int


def read_new_password(
    environ: Mapping[str, str] | None = None,
    prompt: Callable[[str], str] = getpass.getpass,
) -> str:
    """Return the new password from the env var, or from two hidden prompts."""

    env = os.environ if environ is None else environ
    from_env = env.get(PASSWORD_ENV_VAR)
    if from_env:
        return from_env

    first = prompt("New password (hidden): ")
    second = prompt("Repeat the new password: ")
    if first != second:
        raise PasswordResetError("The two passwords do not match.")
    return first


def check_password_strength(password: str) -> None:
    try:
        validate_password_strength(password)
    except HTTPException as exc:
        raise PasswordResetError(str(exc.detail)) from None


async def reset_user_password(
    email: str,
    new_password: str,
    session_factory: async_sessionmaker[AsyncSession] = AsyncSessionLocal,
) -> PasswordResetResult:
    check_password_strength(new_password)
    normalized_email = normalize_email(email)

    async with session_factory() as db:
        result = await db.execute(
            select(User).where(User.email == normalized_email)
        )
        user = result.scalar_one_or_none()
        if user is None:
            raise PasswordResetError(f"No user has the email {normalized_email}.")

        user.password_hash = hash_password(new_password)
        user.token_version += 1
        await revoke_all_user_tokens(db, user.id)
        await db.commit()

        return PasswordResetResult(
            email=user.email,
            token_version=user.token_version,
        )


async def run_cli(
    argv: list[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    prompt: Callable[[str], str] = getpass.getpass,
    out: TextIO | None = None,
    err: TextIO | None = None,
    session_factory: async_sessionmaker[AsyncSession] = AsyncSessionLocal,
) -> int:
    stdout = sys.stdout if out is None else out
    stderr = sys.stderr if err is None else err
    env = os.environ if environ is None else environ

    parser = argparse.ArgumentParser(
        description=(
            "Set a new password for one user, sign them out everywhere, and "
            "leave their role and plan unchanged."
        ),
    )
    parser.add_argument("email", help="Email address of the account to reset.")
    args = parser.parse_args(argv)

    try:
        new_password = read_new_password(env, prompt)
        if env.get(PASSWORD_ENV_VAR):
            print(
                f"Read the new password from {PASSWORD_ENV_VAR}. "
                "Remove it from this shell when you are done.",
                file=stdout,
            )
        result = await reset_user_password(
            args.email,
            new_password,
            session_factory=session_factory,
        )
    except PasswordResetError as exc:
        print(f"Password not changed: {exc}", file=stderr)
        return 1

    print(
        f"Password reset for {result.email}. Every existing session for this "
        "user is now signed out. Give the new password to the user over a "
        "private channel and ask them to change it after signing in.",
        file=stdout,
    )
    return 0


def main() -> int:
    return asyncio.run(run_cli())


if __name__ == "__main__":
    raise SystemExit(main())
