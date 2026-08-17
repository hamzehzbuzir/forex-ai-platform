from __future__ import annotations

import uuid

import pytest

from app.database.session import AsyncSessionLocal, create_tables
from app.models.user import User
from app.services.notification_service import (
    create_notification,
    list_notifications,
    mark_all_read,
    mark_read,
    unread_count,
)


@pytest.fixture(autouse=True)
async def _tables():
    await create_tables()


async def _make_user(db) -> User:
    user = User(
        full_name="Notification Test User",
        email=f"notif-{uuid.uuid4()}@example.com",
        password_hash="not-a-real-hash",
    )
    db.add(user)
    await db.flush()
    return user


async def test_create_notification_rejects_unknown_type():
    async with AsyncSessionLocal() as db:
        user = await _make_user(db)
        with pytest.raises(ValueError, match="Unknown notification type"):
            await create_notification(
                db, user_id=user.id, type="NOT_A_REAL_TYPE", title="x", message="x"
            )


async def test_new_notification_starts_unread_and_counts_correctly():
    async with AsyncSessionLocal() as db:
        user = await _make_user(db)
        await create_notification(
            db, user_id=user.id, type="TRADE_OPENED", title="Trade opened", message="EURUSD BUY"
        )
        await db.commit()

        assert await unread_count(db, user_id=user.id) == 1

        notifications = await list_notifications(db, user_id=user.id)
        assert len(notifications) == 1
        assert notifications[0].read_at is None


async def test_mark_read_is_idempotent_and_scoped_to_the_owning_user():
    async with AsyncSessionLocal() as db:
        owner = await _make_user(db)
        other = await _make_user(db)
        notification = await create_notification(
            db, user_id=owner.id, type="MT5_DISCONNECTED", title="Disconnected", message="..."
        )
        await db.commit()

        # A different user can't mark someone else's notification read.
        wrong_user_result = await mark_read(db, notification_id=notification.id, user_id=other.id)
        assert wrong_user_result is False

        first_call = await mark_read(db, notification_id=notification.id, user_id=owner.id)
        second_call = await mark_read(db, notification_id=notification.id, user_id=owner.id)
        await db.commit()

        assert first_call is True
        assert second_call is False
        assert await unread_count(db, user_id=owner.id) == 0


async def test_mark_all_read_only_touches_the_given_user():
    async with AsyncSessionLocal() as db:
        user_a = await _make_user(db)
        user_b = await _make_user(db)
        await create_notification(db, user_id=user_a.id, type="AI_PAUSED", title="a", message="a")
        await create_notification(db, user_id=user_a.id, type="AI_PAUSED", title="b", message="b")
        await create_notification(db, user_id=user_b.id, type="AI_PAUSED", title="c", message="c")
        await db.commit()

        touched = await mark_all_read(db, user_id=user_a.id)
        await db.commit()

        assert touched == 2
        assert await unread_count(db, user_id=user_a.id) == 0
        assert await unread_count(db, user_id=user_b.id) == 1


async def test_unread_only_filter_excludes_read_notifications():
    async with AsyncSessionLocal() as db:
        user = await _make_user(db)
        first = await create_notification(
            db, user_id=user.id, type="TRADE_CLOSED", title="a", message="a"
        )
        await create_notification(db, user_id=user.id, type="TRADE_CLOSED", title="b", message="b")
        await db.commit()

        await mark_read(db, notification_id=first.id, user_id=user.id)
        await db.commit()

        unread = await list_notifications(db, user_id=user.id, unread_only=True)
        assert len(unread) == 1
        assert unread[0].title == "b"
