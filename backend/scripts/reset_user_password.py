"""Operator CLI: set a new password for one user who is locked out.

There is no self-service password reset yet, so an operator resets it by hand
after confirming the person's identity through the support channel.

Run from backend/ against the database configured in the environment:

    python -m scripts.reset_user_password user@example.com

Before anything is written, the script prints the database host and name it
is connected to (never the password or the full URL) and the account's email,
status and role. It then asks the operator to type the account's email to
confirm. Pass --yes to skip that prompt in a script; the details are still
printed.

The new password is read with a hidden prompt (asked twice), or from the
RESET_USER_PASSWORD environment variable for non-interactive use. The script
never prints or logs the password.

It changes only the password. Role, plan, status and every other field stay as
they were. It also bumps the user's token_version, which invalidates every
access token already issued, and revokes all of the user's refresh tokens, so
every device is signed out. A SUSPENDED or EXPIRED account still cannot sign
in afterwards; the script says so.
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
from typing import Any, TextIO

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi import HTTPException  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.core.enums import UserStatus  # noqa: E402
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
    status: str


@dataclass(frozen=True)
class AccountSummary:
    """What the operator sees before confirming. Never holds a secret."""

    email: str
    status: str
    role: str


@dataclass(frozen=True)
class DatabaseTarget:
    """Where the reset will be written. Host and name only, no credentials."""

    host: str
    name: str


def _enum_text(value: Any) -> str:
    return str(getattr(value, "value", value))


def describe_database(url: Any) -> DatabaseTarget:
    """Host and database name of a SQLAlchemy URL, without user or password."""

    try:
        parsed = make_url(str(url)) if isinstance(url, str) else url
        backend = parsed.get_backend_name()
        host = parsed.host or ("local file" if backend == "sqlite" else "unknown")
        if parsed.port:
            host = f"{host}:{parsed.port}"
        name = parsed.database or "unknown"
    except Exception:  # noqa: BLE001 - a display helper must not fail the CLI
        return DatabaseTarget(host="unknown", name="unknown")

    return DatabaseTarget(host=str(host), name=str(name))


def database_target(
    session_factory: async_sessionmaker[AsyncSession],
) -> DatabaseTarget:
    """The database this session factory actually writes to."""

    bind = getattr(session_factory, "kw", {}).get("bind")
    url = getattr(bind, "url", None)
    return describe_database(url if url is not None else settings.database_url)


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
    confirm: Callable[[AccountSummary], bool] | None = None,
) -> PasswordResetResult:
    """Set the password and sign the user out everywhere.

    `confirm`, when given, sees the account before anything changes; if it
    returns False nothing is written.
    """

    check_password_strength(new_password)
    normalized_email = normalize_email(email)

    async with session_factory() as db:
        result = await db.execute(
            select(User).where(User.email == normalized_email)
        )
        user = result.scalar_one_or_none()
        if user is None:
            raise PasswordResetError(f"No user has the email {normalized_email}.")

        if confirm is not None:
            summary = AccountSummary(
                email=user.email,
                status=_enum_text(user.status),
                role=_enum_text(user.role),
            )
            if not confirm(summary):
                raise PasswordResetError("Not confirmed. Nothing was changed.")

        user.password_hash = hash_password(new_password)
        user.token_version += 1
        await revoke_all_user_tokens(db, user.id)
        await db.commit()

        return PasswordResetResult(
            email=user.email,
            token_version=user.token_version,
            status=_enum_text(user.status),
        )


def _inactive_warning(status: str) -> str:
    return (
        f"This account's status is {status}, so the user still cannot sign "
        "in after the reset until an admin sets it back to ACTIVE."
    )


async def run_cli(
    argv: list[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    prompt: Callable[[str], str] = getpass.getpass,
    confirm_input: Callable[[str], str] = input,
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
            "leave their role, plan and status unchanged."
        ),
    )
    parser.add_argument("email", help="Email address of the account to reset.")
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Do not ask to type the email to confirm (details are still printed).",
    )
    args = parser.parse_args(argv)

    target = database_target(session_factory)
    print(
        f"Database: {target.name} on {target.host} (APP_ENV={settings.app_env})",
        file=stdout,
    )

    def confirm(summary: AccountSummary) -> bool:
        print(
            f"Account: {summary.email} | status {summary.status} | "
            f"role {summary.role}",
            file=stdout,
        )
        if summary.status != UserStatus.ACTIVE.value:
            print(f"Warning: {_inactive_warning(summary.status)}", file=stdout)

        if args.yes:
            print("--yes given: not asking for confirmation.", file=stdout)
            return True

        try:
            answer = confirm_input(
                f"Type the account's email to change its password in "
                f"{target.name} on {target.host}: "
            )
        except (EOFError, OSError):
            # No terminal to ask on: treat as not confirmed.
            return False

        return answer.strip().lower() == summary.email.lower()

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
            confirm=confirm,
        )
    except PasswordResetError as exc:
        print(f"Password not changed: {exc}", file=stderr)
        return 1

    print(
        f"Password changed for {result.email} in {target.name} on "
        f"{target.host}. All of this user's refresh tokens were revoked and "
        "their earlier access tokens no longer work, so every device has to "
        "sign in again.",
        file=stdout,
    )
    if result.status == UserStatus.ACTIVE.value:
        print(
            "Give the new password to the user over a private channel and ask "
            "them to change it after signing in.",
            file=stdout,
        )
    else:
        print(
            f"{_inactive_warning(result.status)} Do not tell them they can "
            "sign in yet.",
            file=stdout,
        )
    return 0


def main() -> int:
    return asyncio.run(run_cli())


if __name__ == "__main__":
    raise SystemExit(main())
