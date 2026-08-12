from datetime import datetime
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
)
from app.core.localization import normalize_locale

from app.core.enums import (
    SubscriptionPlan,
    UserRole,
    UserStatus,
)



class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    full_name: str
    email: EmailStr
    phone: str | None
    country: str | None
    timezone: str
    language: str
    role: UserRole
    status: UserStatus
    plan: SubscriptionPlan
    account_limit: int
    is_email_verified: bool
    subscription_expires_at: datetime | None
    last_login_at: datetime | None
    created_at: datetime
    updated_at: datetime


class UserProfileUpdate(BaseModel):
    full_name: str | None = Field(
        default=None,
        min_length=3,
        max_length=160,
    )
    phone: str | None = Field(
        default=None,
        max_length=40,
    )
    country: str | None = Field(
        default=None,
        max_length=100,
    )
    timezone: str | None = Field(
        default=None,
        min_length=2,
        max_length=100,
    )
    language: str | None = Field(
    default=None,
    min_length=2,
    max_length=64,
)

@field_validator("language")
@classmethod
def validate_language(
    cls,
    value: str | None,
) -> str | None:
    if value is None:
        return None

    return normalize_locale(value)


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(
        min_length=8,
        max_length=128,
    )


class DeleteAccountRequest(BaseModel):
    password: str
    confirmation: str
