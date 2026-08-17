from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import JSON, DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, UUIDPrimaryKeyMixin, utc_now


class AuditLog(UUIDPrimaryKeyMixin, Base):
    """Append-only record of sensitive actions.

    Deliberately has no updated_at / mutation support - an audit trail that
    can be edited after the fact isn't an audit trail. user_id uses
    ON DELETE SET NULL rather than CASCADE so a deleted account's history
    survives the deletion, with actor_label preserving a human-readable
    identity even after the FK is nulled out.
    """

    __tablename__ = "audit_logs"

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )

    user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True, nullable=True
    )
    actor_label: Mapped[str] = mapped_column(String(255), nullable=False)

    # Dotted action names, e.g. "mt5_account.disconnect", "trading.paused",
    # "admin.subscription.override".
    action: Mapped[str] = mapped_column(String(100), index=True, nullable=False)

    resource_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    resource_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    event_metadata: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
