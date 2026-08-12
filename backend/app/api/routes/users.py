from fastapi import APIRouter, HTTPException, status
from sqlalchemy import delete

from app.api.deps import (
    CurrentUser,
    DatabaseSession,
)
from app.core.security import (
    hash_password,
    verify_password,
)
from app.models.user import User
from app.schemas.common import MessageResponse
from app.schemas.user import (
    ChangePasswordRequest,
    DeleteAccountRequest,
    UserProfileUpdate,
    UserResponse,
)
from app.services.auth_service import (
    revoke_all_user_tokens,
    validate_password_strength,
)

router = APIRouter(
    prefix="/users",
    tags=["Users"],
)


@router.get(
    "/me",
    response_model=UserResponse,
)
async def get_me(
    current_user: CurrentUser,
) -> UserResponse:
    return UserResponse.model_validate(
        current_user
    )


@router.patch(
    "/me",
    response_model=UserResponse,
)
async def update_me(
    payload: UserProfileUpdate,
    current_user: CurrentUser,
    db: DatabaseSession,
) -> UserResponse:
    values = payload.model_dump(
        exclude_unset=True
    )

    for field_name, value in values.items():
        if isinstance(value, str):
            value = value.strip() or None

        setattr(current_user, field_name, value)

    await db.commit()
    await db.refresh(current_user)

    return UserResponse.model_validate(
        current_user
    )


@router.post(
    "/me/change-password",
    response_model=MessageResponse,
)
async def change_password(
    payload: ChangePasswordRequest,
    current_user: CurrentUser,
    db: DatabaseSession,
) -> MessageResponse:
    if not verify_password(
        payload.current_password,
        current_user.password_hash,
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect.",
        )

    validate_password_strength(
        payload.new_password
    )

    if payload.current_password == payload.new_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password must be different.",
        )

    current_user.password_hash = hash_password(
        payload.new_password
    )

    current_user.token_version += 1

    await revoke_all_user_tokens(
        db,
        current_user.id,
    )

    await db.commit()

    return MessageResponse(
        message=(
            "Password changed. Sign in again on "
            "all devices."
        )
    )


@router.delete(
    "/me",
    response_model=MessageResponse,
)
async def delete_me(
    payload: DeleteAccountRequest,
    current_user: CurrentUser,
    db: DatabaseSession,
) -> MessageResponse:
    if payload.confirmation != "DELETE":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail='Type "DELETE" exactly to confirm.',
        )

    if not verify_password(
        payload.password,
        current_user.password_hash,
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password is incorrect.",
        )

    await db.execute(
        delete(User).where(
            User.id == current_user.id
        )
    )
    await db.commit()

    return MessageResponse(
        message="Account deleted permanently."
    )
