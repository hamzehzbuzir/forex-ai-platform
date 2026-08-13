from typing import Annotated
from uuid import UUID

from fastapi import (
    Depends,
    HTTPException,
    status,
)
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.enums import UserRole, UserStatus
from app.core.security import decode_token
from app.database.session import get_db
from app.models.user import User

oauth2_scheme = OAuth2PasswordBearer(
    tokenUrl=f"{settings.api_v1_prefix}/auth/token"
)

DatabaseSession = Annotated[
    AsyncSession,
    Depends(get_db),
]


async def get_current_user(
    token: Annotated[
        str,
        Depends(oauth2_scheme),
    ],
    db: DatabaseSession,
) -> User:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials.",
        headers={"WWW-Authenticate": "Bearer"},
    )

    try:
        payload = decode_token(
            token,
            expected_type="access",
        )
        user_id = UUID(payload["sub"])
    except (ValueError, TypeError) as exc:
        raise credentials_exception from exc

    user = await db.get(User, user_id)

    if not user:
        raise credentials_exception

    if payload.get("ver") != user.token_version:
        raise credentials_exception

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


CurrentUser = Annotated[
    User,
    Depends(get_current_user),
]


async def get_current_admin(
    current_user: CurrentUser,
) -> User:
    if current_user.role != UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator access is required.",
        )

    return current_user


CurrentAdmin = Annotated[
    User,
    Depends(get_current_admin),
]
