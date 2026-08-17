from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import JSON, DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, UUIDPrimaryKeyMixin, utc_now

# Kept as plain strings rather than a DB enum so new event types can be
# added without a migration - the API layer is the place that should
# validate against this set, not the column type.
NOTIFICATION_TYPES: tuple[str, ...] = (
    "TRADE_OPENED",
    "TRADE_CLOSED",
    "STOP_LOSS_HIT",
    "TAKE_PROFIT_HIT",
    "RISK_LIMIT_REACHED",
    "AI_PAUSED",
    "AI_RESUMED",
    "MT5_DISCONNECTED",
    "SUBSCRIPTION_EXPIRING",
    "MODEL_PROMOTED",
)


class Notification(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "notifications"

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )

    type: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    message: Mapped[str] = mapped_column(String(2000), nullable=False)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    event_metadata: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
