from uuid import UUID

from fastapi import APIRouter, HTTPException, status

from app.api.deps import CurrentUser, DatabaseSession
from app.schemas.notification import (
    MarkReadResponse,
    NotificationListResponse,
    NotificationResponse,
)
from app.services.notification_service import (
    list_notifications,
    mark_all_read,
    mark_read,
    unread_count,
)

router = APIRouter(
    prefix="/notifications",
    tags=["Notifications"],
)


@router.get("", response_model=NotificationListResponse)
async def get_notifications(
    current_user: CurrentUser,
    db: DatabaseSession,
    unread_only: bool = False,
    limit: int = 50,
) -> NotificationListResponse:
    notifications = await list_notifications(
        db, user_id=current_user.id, unread_only=unread_only, limit=limit
    )
    count = await unread_count(db, user_id=current_user.id)
    return NotificationListResponse(
        notifications=[
            NotificationResponse.model_validate(n) for n in notifications
        ],
        unread_count=count,
    )


@router.post("/{notification_id}/read", response_model=MarkReadResponse)
async def mark_notification_read(
    notification_id: UUID,
    current_user: CurrentUser,
    db: DatabaseSession,
) -> MarkReadResponse:
    updated = await mark_read(db, notification_id=notification_id, user_id=current_user.id)
    if not updated:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Notification not found.",
        )
    await db.commit()
    return MarkReadResponse(marked_read=1)


@router.post("/read-all", response_model=MarkReadResponse)
async def mark_all_notifications_read(
    current_user: CurrentUser,
    db: DatabaseSession,
) -> MarkReadResponse:
    count = await mark_all_read(db, user_id=current_user.id)
    await db.commit()
    return MarkReadResponse(marked_read=count)
