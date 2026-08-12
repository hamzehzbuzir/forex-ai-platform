from datetime import datetime
from uuid import UUID

from pydantic import BaseModel

from app.core.enums import (
    SubscriptionPlan,
    UserStatus,
)
from app.schemas.user import UserResponse


class AdminUserUpdate(BaseModel):
    status: UserStatus | None = None
    plan: SubscriptionPlan | None = None
    subscription_expires_at: datetime | None = None
    is_email_verified: bool | None = None


class AdminUserListResponse(BaseModel):
    users: list[UserResponse]
    total: int
    page: int
    page_size: int


class AdminSummaryResponse(BaseModel):
    total_users: int
    active_users: int
    suspended_users: int
    expired_users: int
    starter_users: int
    pro_users: int
    ultimate_users: int
    mt5_accounts: int
