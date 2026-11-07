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
    database_target,
    describe_database,
    read_new_password,
    reset_user_password,
    run_cli,
)

OLD_PASSWORD = "OldPassword1"
NEW_PASSWORD = "BrandNewPass7"


@pytest.fixture(autouse=True)
async def _tables():
    await create_tables()


async def _make_user_with_sessions(
    *, sessions: int = 2, status: UserStatus = UserStatus.SUSPENDED
) -> User:
    async with AsyncSessionLocal() as db:
        user = User(
            full_name="Locked Out User",
            email=f"locked-out-{uuid.uuid4()}@example.com",
            password_hash=hash_password(OLD_PASSWORD),
            role=UserRole.USER,
            status=status,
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
        confirm_input=lambda _label: user.email,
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


# ---------------------------------------------------------------------
# Confirmation: show where the write goes and to whom, then ask.
# ---------------------------------------------------------------------


def test_database_description_never_includes_credentials():
    target = describe_database(
        "postgresql+asyncpg://forexai:s3cret-Pa55@db.example.com:5432/forexai_prod"
    )

    assert target.host == "db.example.com:5432"
    assert target.name == "forexai_prod"
    assert "s3cret-Pa55" not in repr(target)
    assert "forexai:" not in repr(target)


def test_database_target_reads_the_session_factory_in_use():
    target = database_target(AsyncSessionLocal)

    # The suite runs on a SQLite file; that is what the CLI must report.
    assert target.host == "local file"
    assert target.name.endswith("test_forexai.db")


async def _cli(user_email: str, *args: str, confirm_input, environ=None):
    out = io.StringIO()
    err = io.StringIO()
    code = await run_cli(
        [user_email, *args],
        environ={PASSWORD_ENV_VAR: NEW_PASSWORD} if environ is None else environ,
        confirm_input=confirm_input,
        out=out,
        err=err,
    )
    return code, out.getvalue(), err.getvalue()


async def test_cli_shows_database_and_account_before_asking():
    user = await _make_user_with_sessions(sessions=1, status=UserStatus.ACTIVE)
    target = database_target(AsyncSessionLocal)
    out = io.StringIO()
    err = io.StringIO()
    asked: list[str] = []

    def confirm_input(label: str) -> str:
        # By the time the question is asked, the operator has already seen
        # the database and the account it is about to change.
        shown = out.getvalue()
        assert f"Database: {target.name} on {target.host}" in shown
        assert f"Account: {user.email} | status ACTIVE | role USER" in shown
        asked.append(label)
        return user.email.upper()

    code = await run_cli(
        [user.email],
        environ={PASSWORD_ENV_VAR: NEW_PASSWORD},
        confirm_input=confirm_input,
        out=out,
        err=err,
    )
    out, err = out.getvalue(), err.getvalue()

    assert code == 0
    assert len(asked) == 1
    assert target.name in asked[0]
    assert NEW_PASSWORD not in out + err + "".join(asked)
    assert "ask them to change it after signing in" in out
    stored, _ = await _load(user.id)
    assert verify_password(NEW_PASSWORD, stored.password_hash)


async def test_cli_changes_nothing_when_the_typed_email_does_not_match():
    user = await _make_user_with_sessions(sessions=1, status=UserStatus.ACTIVE)

    code, out, err = await _cli(
        user.email, confirm_input=lambda _label: "someone-else@example.com"
    )

    assert code == 1
    assert "Password not changed" in err
    assert "Nothing was changed" in err
    stored, tokens = await _load(user.id)
    assert verify_password(OLD_PASSWORD, stored.password_hash)
    assert stored.token_version == 3
    assert tokens[0].revoked_at is None


async def test_cli_without_a_terminal_and_without_yes_changes_nothing():
    user = await _make_user_with_sessions(sessions=0, status=UserStatus.ACTIVE)

    def no_terminal(_label: str) -> str:
        raise EOFError

    code, _out, err = await _cli(user.email, confirm_input=no_terminal)

    assert code == 1
    assert "Nothing was changed" in err
    stored, _ = await _load(user.id)
    assert verify_password(OLD_PASSWORD, stored.password_hash)


async def test_cli_yes_flag_skips_the_question_but_still_shows_the_target():
    user = await _make_user_with_sessions(sessions=0, status=UserStatus.ACTIVE)

    def must_not_ask(_label: str) -> str:
        raise AssertionError("--yes must not prompt")

    code, out, _err = await _cli(user.email, "--yes", confirm_input=must_not_ask)

    assert code == 0
    assert "Database: " in out
    assert f"Account: {user.email}" in out
    stored, _ = await _load(user.id)
    assert verify_password(NEW_PASSWORD, stored.password_hash)


async def test_cli_warns_that_a_suspended_user_still_cannot_sign_in():
    user = await _make_user_with_sessions(sessions=0, status=UserStatus.SUSPENDED)

    code, out, _err = await _cli(user.email, "--yes", confirm_input=input)

    assert code == 0
    assert "Warning: This account's status is SUSPENDED" in out
    assert "still cannot sign in" in out
    # The closing message must not tell the operator the user can sign in.
    assert "ask them to change it after signing in" not in out
    stored, _ = await _load(user.id)
    assert stored.status == UserStatus.SUSPENDED
