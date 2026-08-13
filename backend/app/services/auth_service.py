from datetime import (
    UTC,
    datetime,
    timedelta,
)
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.enums import UserStatus
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_token,
    spend_password_verification_time,
    verify_password,
)
from app.database.base import utc_now
from app.models.refresh_token import RefreshToken
from app.models.user import User
from app.schemas.auth import TokenPair


def normalize_email(email: str) -> str:
    return email.strip().lower()


def as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)

    return value.astimezone(UTC)


def validate_password_strength(password: str) -> None:
    if len(password) < 8:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Password must contain at least 8 characters.",
        )

    if not any(character.isupper() for character in password):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Password must include an uppercase letter.",
        )

    if not any(character.isdigit() for character in password):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Password must include a number.",
        )


async def get_user_by_email(
    db: AsyncSession,
    email: str,
) -> User | None:
    result = await db.execute(
        select(User).where(
            User.email == normalize_email(email)
        )
    )
    return result.scalar_one_or_none()


async def authenticate_user(
    db: AsyncSession,
    *,
    email: str,
    password: str,
) -> User:
    user = await get_user_by_email(db, email)

    invalid_credentials = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Incorrect email or password.",
        headers={"WWW-Authenticate": "Bearer"},
    )

    if not user:
        # Match the cost of the branch below so an unknown address cannot be
        # told apart from a known one by response time.
        spend_password_verification_time()
        raise invalid_credentials

    if not verify_password(
        password,
        user.password_hash,
    ):
        raise invalid_credentials

    if user.status == UserStatus.SUSPENDED:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account is suspended.",
        )

    if user.status == UserStatus.EXPIRED:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This subscription has expired.",
        )

    return user


async def issue_token_pair(
    db: AsyncSession,
    user: User,
) -> TokenPair:
    access_token = create_access_token(
        str(user.id),
        role=user.role.value,
        status=user.status.value,
        token_version=user.token_version,
    )
    refresh_token = create_refresh_token(
        str(user.id)
    )

    stored_refresh_token = RefreshToken(
        user_id=user.id,
        token_hash=hash_token(refresh_token),
        expires_at=datetime.now(UTC)
        + timedelta(
            days=settings.refresh_token_expire_days
        ),
    )

    db.add(stored_refresh_token)
    await db.flush()

    return TokenPair(
        access_token=access_token,
        refresh_token=refresh_token,
        access_token_expires_in=(
            settings.access_token_expire_minutes
            * 60
        ),
    )


async def rotate_refresh_token(
    db: AsyncSession,
    refresh_token: str,
) -> tuple[User, TokenPair]:
    try:
        payload = decode_token(
            refresh_token,
            expected_type="refresh",
        )
        user_id = UUID(payload["sub"])
    except (ValueError, TypeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token.",
        ) from exc

    token_digest = hash_token(refresh_token)

    result = await db.execute(
        select(RefreshToken).where(
            RefreshToken.token_hash
            == token_digest
        )
    )
    stored_token = result.scalar_one_or_none()

    now = datetime.now(UTC)

    if (
        not stored_token
        or stored_token.revoked_at is not None
        or as_utc(stored_token.expires_at) <= now
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token is unavailable or revoked.",
        )

    user = await db.get(User, user_id)

    if not user or user.status != UserStatus.ACTIVE:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is not active.",
        )

    stored_token.revoked_at = utc_now()
    new_tokens = await issue_token_pair(db, user)

    return user, new_tokens


async def revoke_refresh_token(
    db: AsyncSession,
    refresh_token: str,
) -> None:
    token_digest = hash_token(refresh_token)

    result = await db.execute(
        select(RefreshToken).where(
            RefreshToken.token_hash
            == token_digest
        )
    )
    stored_token = result.scalar_one_or_none()

    if stored_token and stored_token.revoked_at is None:
        stored_token.revoked_at = utc_now()


async def revoke_all_user_tokens(
    db: AsyncSession,
    user_id: UUID,
) -> None:
    # A single UPDATE rather than hydrating every outstanding token row and
    # dirtying it one at a time. Tokens live for 30 days and one is issued per
    # login, so an active user accumulates a lot of them.
    await db.execute(
        update(RefreshToken)
        .where(
            RefreshToken.user_id == user_id,
            RefreshToken.revoked_at.is_(None),
        )
        .values(revoked_at=utc_now())
        .execution_options(
            synchronize_session=False,
        )
    )


async def delete_expired_refresh_tokens(
    db: AsyncSession,
) -> int:
    result = await db.execute(
        delete(RefreshToken).where(
            RefreshToken.expires_at < utc_now()
        )
    )
    return result.rowcount or 0
