from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog


async def record_audit_event(
    db: AsyncSession,
    *,
    action: str,
    actor_label: str = "system",
    user_id: UUID | None = None,
    resource_type: str | None = None,
    resource_id: str | None = None,
    ip_address: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> AuditLog:
    """Record a sensitive action. Adds to the session but does not commit -
    callers are expected to commit alongside the action being audited, so a
    failed commit rolls back the audit entry with it rather than leaving a
    log entry for an action that never actually happened.
    """
    entry = AuditLog(
        action=action,
        actor_label=actor_label,
        user_id=user_id,
        resource_type=resource_type,
        resource_id=resource_id,
        ip_address=ip_address,
        event_metadata=metadata,
    )
    db.add(entry)
    await db.flush()
    return entry


async def list_audit_events(
    db: AsyncSession,
    *,
    user_id: UUID | None = None,
    action: str | None = None,
    limit: int = 100,
) -> list[AuditLog]:
    limit = max(1, min(limit, 500))
    query = select(AuditLog).order_by(AuditLog.created_at.desc()).limit(limit)
    if user_id is not None:
        query = query.where(AuditLog.user_id == user_id)
    if action is not None:
        query = query.where(AuditLog.action == action)

    result = await db.execute(query)
    return list(result.scalars().all())
