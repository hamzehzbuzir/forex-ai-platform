from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.base import utc_now
from app.models.notification import NOTIFICATION_TYPES, Notification


def _validate_type(notification_type: str) -> None:
    if notification_type not in NOTIFICATION_TYPES:
        raise ValueError(
            f"Unknown notification type {notification_type!r}; "
            f"expected one of {NOTIFICATION_TYPES}"
        )


async def create_notification(
    db: AsyncSession,
    *,
    user_id: UUID,
    type: str,
    title: str,
    message: str,
    metadata: dict[str, Any] | None = None,
) -> Notification:
    _validate_type(type)
    notification = Notification(
        user_id=user_id,
        type=type,
        title=title,
        message=message,
        event_metadata=metadata,
    )
    db.add(notification)
    await db.flush()
    return notification


async def list_notifications(
    db: AsyncSession,
    *,
    user_id: UUID,
    unread_only: bool = False,
    limit: int = 50,
) -> list[Notification]:
    limit = max(1, min(limit, 200))
    query = (
        select(Notification)
        .where(Notification.user_id == user_id)
        .order_by(Notification.created_at.desc())
        .limit(limit)
    )
    if unread_only:
        query = query.where(Notification.read_at.is_(None))

    result = await db.execute(query)
    return list(result.scalars().all())


async def unread_count(db: AsyncSession, *, user_id: UUID) -> int:
    query = select(func.count()).select_from(Notification).where(
        Notification.user_id == user_id, Notification.read_at.is_(None)
    )
    result = await db.execute(query)
    return int(result.scalar_one())


async def mark_read(db: AsyncSession, *, notification_id: UUID, user_id: UUID) -> bool:
    """Returns True if a matching, previously-unread notification was updated."""
    result = await db.execute(
        update(Notification)
        .where(
            Notification.id == notification_id,
            Notification.user_id == user_id,
            Notification.read_at.is_(None),
        )
        .values(read_at=utc_now())
    )
    return result.rowcount > 0


async def mark_all_read(db: AsyncSession, *, user_id: UUID) -> int:
    result = await db.execute(
        update(Notification)
        .where(Notification.user_id == user_id, Notification.read_at.is_(None))
        .values(read_at=utc_now())
    )
    return result.rowcount
