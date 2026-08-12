from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    Integer,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.enums import (
    ACCOUNT_LIMITS,
    SubscriptionPlan,
    UserRole,
    UserStatus,
)
from app.database.base import (
    Base,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
)

if TYPE_CHECKING:
    from app.models.mt5_account import MT5Account
    from app.models.refresh_token import RefreshToken


class User(
    UUIDPrimaryKeyMixin,
    TimestampMixin,
    Base,
):
    __tablename__ = "users"

    full_name: Mapped[str] = mapped_column(
        String(160),
        nullable=False,
    )

    email: Mapped[str] = mapped_column(
        String(320),
        unique=True,
        index=True,
        nullable=False,
    )

    password_hash: Mapped[str] = mapped_column(
        String(512),
        nullable=False,
    )

    token_version: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )

    phone: Mapped[str | None] = mapped_column(
        String(40),
        nullable=True,
    )

    country: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    timezone: Mapped[str] = mapped_column(
        String(100),
        default="UTC",
        nullable=False,
    )

    language: Mapped[str] = mapped_column(
    String(64),
    default="auto",
    nullable=False,
)

    role: Mapped[UserRole] = mapped_column(
        Enum(
            UserRole,
            name="user_role",
            native_enum=False,
        ),
        default=UserRole.USER,
        index=True,
        nullable=False,
    )

    status: Mapped[UserStatus] = mapped_column(
        Enum(
            UserStatus,
            name="user_status",
            native_enum=False,
        ),
        default=UserStatus.ACTIVE,
        index=True,
        nullable=False,
    )

    plan: Mapped[SubscriptionPlan] = mapped_column(
        Enum(
            SubscriptionPlan,
            name="subscription_plan",
            native_enum=False,
        ),
        default=SubscriptionPlan.STARTER,
        nullable=False,
    )

    subscription_expires_at: Mapped[
        datetime | None
    ] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    is_email_verified: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
    )

    last_login_at: Mapped[datetime | None] = (
        mapped_column(
            DateTime(timezone=True),
            nullable=True,
        )
    )

    refresh_tokens: Mapped[
        list["RefreshToken"]
    ] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
    )

    mt5_accounts: Mapped[
        list["MT5Account"]
    ] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
    )

    @property
    def account_limit(self) -> int:
        return ACCOUNT_LIMITS[self.plan]
