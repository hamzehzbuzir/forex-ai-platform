from __future__ import annotations

import io
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core.enums import SubscriptionPlan, UserRole, UserStatus
from app.core.security import hash_password, verify_password
from app.database.base import utc_now
from app.database.session import AsyncSessionLocal, create_tables
from app.models.refresh_token import RefreshToken
from app.models.user import User
from scripts.reset_user_password import (
    PASSWORD_ENV_VAR,
    PasswordResetError,
    read_new_password,
    reset_user_password,
    run_cli,
)

OLD_PASSWORD = "OldPassword1"
NEW_PASSWORD = "BrandNewPass7"


@pytest.fixture(autouse=True)
async def _tables():
    await create_tables()


async def _make_user_with_sessions(*, sessions: int = 2) -> User:
    async with AsyncSessionLocal() as db:
        user = User(
            full_name="Locked Out User",
            email=f"locked-out-{uuid.uuid4()}@example.com",
            password_hash=hash_password(OLD_PASSWORD),
            role=UserRole.USER,
            status=UserStatus.SUSPENDED,
            plan=SubscriptionPlan.PRO,
            token_version=3,
        )
        db.add(user)
        await db.flush()
        for _ in range(sessions):
            db.add(
                RefreshToken(
                    user_id=user.id,
                    token_hash=uuid.uuid4().hex,
                    expires_at=utc_now() + timedelta(days=30),
                )
            )
        await db.commit()
        return user


async def _load(user_id) -> tuple[User, list[RefreshToken]]:
    async with AsyncSessionLocal() as db:
        user = (
            await db.execute(select(User).where(User.id == user_id))
        ).scalar_one()
        tokens = list(
            (
                await db.execute(
                    select(RefreshToken).where(RefreshToken.user_id == user_id)
                )
            ).scalars()
        )
        return user, tokens


async def test_reset_sets_new_password_and_signs_out_everywhere():
    user = await _make_user_with_sessions(sessions=2)

    result = await reset_user_password(f"  {user.email.upper()} ", NEW_PASSWORD)

    stored, tokens = await _load(user.id)
    assert result.email == user.email
    assert verify_password(NEW_PASSWORD, stored.password_hash)
    assert not verify_password(OLD_PASSWORD, stored.password_hash)
    assert stored.token_version == 4
    assert result.token_version == 4
    assert len(tokens) == 2
    assert all(token.revoked_at is not None for token in tokens)


async def test_reset_leaves_role_plan_and_status_unchanged():
    user = await _make_user_with_sessions(sessions=0)

    await reset_user_password(user.email, NEW_PASSWORD)

    stored, _ = await _load(user.id)
    assert stored.role == UserRole.USER
    assert stored.plan == SubscriptionPlan.PRO
    assert stored.status == UserStatus.SUSPENDED


async def test_unknown_email_changes_nothing():
    with pytest.raises(PasswordResetError, match="No user"):
        await reset_user_password("nobody-here@example.com", NEW_PASSWORD)


async def test_weak_password_is_rejected_before_touching_the_user():
    user = await _make_user_with_sessions(sessions=1)

    with pytest.raises(PasswordResetError, match="uppercase"):
        await reset_user_password(user.email, "alllowercase1")

    stored, tokens = await _load(user.id)
    assert verify_password(OLD_PASSWORD, stored.password_hash)
    assert stored.token_version == 3
    assert tokens[0].revoked_at is None


def test_password_comes_from_env_var_without_prompting():
    def fail_prompt(_label: str) -> str:
        raise AssertionError("must not prompt when the env var is set")

    password = read_new_password({PASSWORD_ENV_VAR: NEW_PASSWORD}, fail_prompt)

    assert password == NEW_PASSWORD


def test_password_prompt_requires_two_matching_entries():
    answers = iter([NEW_PASSWORD, "SomethingElse9"])

    with pytest.raises(PasswordResetError, match="do not match"):
        read_new_password({}, lambda _label: next(answers))


async def test_cli_never_prints_the_new_password():
    user = await _make_user_with_sessions(sessions=1)
    out = io.StringIO()
    err = io.StringIO()
    prompts: list[str] = []

    def prompt(label: str) -> str:
        prompts.append(label)
        return NEW_PASSWORD

    code = await run_cli(
        [user.email],
        environ={},
        prompt=prompt,
        out=out,
        err=err,
    )

    assert code == 0
    assert len(prompts) == 2
    assert all(NEW_PASSWORD not in label for label in prompts)
    assert NEW_PASSWORD not in out.getvalue()
    assert NEW_PASSWORD not in err.getvalue()
    assert user.email in out.getvalue()
    stored, _ = await _load(user.id)
    assert verify_password(NEW_PASSWORD, stored.password_hash)


async def test_cli_reports_failure_without_echoing_the_password():
    out = io.StringIO()
    err = io.StringIO()

    code = await run_cli(
        ["nobody-at-all@example.com"],
        environ={PASSWORD_ENV_VAR: NEW_PASSWORD},
        out=out,
        err=err,
    )

    assert code == 1
    assert "Password not changed" in err.getvalue()
    assert NEW_PASSWORD not in out.getvalue()
    assert NEW_PASSWORD not in err.getvalue()
