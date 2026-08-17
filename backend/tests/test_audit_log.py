from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.database.session import AsyncSessionLocal, create_tables
from app.models.audit_log import AuditLog
from app.models.user import User
from app.services.audit_log import list_audit_events, record_audit_event


@pytest.fixture(autouse=True)
async def _tables():
    await create_tables()


async def _make_user(db) -> User:
    user = User(
        full_name="Audit Test User",
        email=f"audit-{uuid.uuid4()}@example.com",
        password_hash="not-a-real-hash",
    )
    db.add(user)
    await db.flush()
    return user


async def test_record_audit_event_persists_expected_fields():
    async with AsyncSessionLocal() as db:
        user = await _make_user(db)
        entry = await record_audit_event(
            db,
            action="mt5_account.disconnect",
            actor_label=f"user:{user.email}",
            user_id=user.id,
            resource_type="mt5_account",
            resource_id="acct-123",
            ip_address="203.0.113.5",
            metadata={"reason": "manual"},
        )
        await db.commit()

        assert entry.id is not None
        assert entry.action == "mt5_account.disconnect"
        assert entry.event_metadata == {"reason": "manual"}


async def test_list_audit_events_filters_by_user_and_action():
    async with AsyncSessionLocal() as db:
        user_a = await _make_user(db)
        user_b = await _make_user(db)
        await record_audit_event(db, action="trading.paused", user_id=user_a.id)
        await record_audit_event(db, action="trading.resumed", user_id=user_a.id)
        await record_audit_event(db, action="trading.paused", user_id=user_b.id)
        await db.commit()

        for_user_a = await list_audit_events(db, user_id=user_a.id)
        assert len(for_user_a) == 2
        assert all(e.user_id == user_a.id for e in for_user_a)

        paused_only = await list_audit_events(db, action="trading.paused")
        assert len(paused_only) == 2
        assert all(e.action == "trading.paused" for e in paused_only)


async def test_deleting_the_user_nulls_out_audit_log_user_id_instead_of_deleting_it():
    async with AsyncSessionLocal() as db:
        user = await _make_user(db)
        entry = await record_audit_event(
            db, action="admin.subscription.override", actor_label=f"user:{user.email}", user_id=user.id
        )
        entry_id = entry.id
        await db.commit()

        await db.delete(user)
        await db.commit()

    # AsyncSessionLocal uses expire_on_commit=False, so re-querying with the
    # same session could return the identity-mapped Python object with its
    # stale in-memory user_id rather than what the DB row now holds. Use a
    # fresh session to force an actual read.
    async with AsyncSessionLocal() as verify_db:
        result = await verify_db.execute(select(AuditLog).where(AuditLog.id == entry_id))
        surviving_entry = result.scalar_one()
        assert surviving_entry.user_id is None
        assert surviving_entry.action == "admin.subscription.override"
