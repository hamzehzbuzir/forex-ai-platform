from __future__ import annotations

import uuid

import pytest

from app.database.session import AsyncSessionLocal, create_tables
from app.models.ai_trade_decision import AITradeDecision
from app.models.mt5_account import MT5Account
from app.models.user import User
from app.core.enums import TradingMode
from app.services.notification_service import list_notifications
from scripts.ai_demo_learning_runner import attach_execution


@pytest.fixture(autouse=True)
async def _tables():
    await create_tables()


async def _make_user_account_decision(db) -> AITradeDecision:
    user = User(
        full_name="Runner Notif Test",
        email=f"runner-notif-{uuid.uuid4()}@example.com",
        password_hash="not-a-real-hash",
    )
    db.add(user)
    await db.flush()

    account = MT5Account(
        user_id=user.id,
        account_name="Runner Notif Account",
        broker_name="Test Broker",
        server_name="Test-Server",
        encrypted_account_number="fake-blob",
        account_fingerprint=f"runner-notif-fp-{uuid.uuid4()}",
        trading_mode=TradingMode.DEMO,
    )
    db.add(account)
    await db.flush()

    decision = AITradeDecision(
        user_id=user.id,
        account_id=account.id,
        symbol="EURUSD",
        timeframe="H1",
        strategy="trend_following",
        direction="BUY",
        status="CANDIDATE",
    )
    db.add(decision)
    await db.flush()
    await db.commit()
    return decision


async def test_attach_execution_fires_trade_opened_notification():
    async with AsyncSessionLocal() as db:
        decision = await _make_user_account_decision(db)
        decision_id = decision.id
        user_id = decision.user_id

    await attach_execution(
        decision_id=decision_id,
        order_ticket=555111,
        position_ticket=555222,
        status="OPEN",
    )

    async with AsyncSessionLocal() as verify_db:
        notifications = await list_notifications(verify_db, user_id=user_id)
        assert len(notifications) == 1
        assert notifications[0].type == "TRADE_OPENED"
        assert "555222" in notifications[0].message


async def test_attach_execution_does_not_notify_for_a_non_open_status():
    async with AsyncSessionLocal() as db:
        decision = await _make_user_account_decision(db)
        decision_id = decision.id
        user_id = decision.user_id

    await attach_execution(
        decision_id=decision_id,
        order_ticket=555333,
        position_ticket=None,
        status="REJECTED",
    )

    async with AsyncSessionLocal() as verify_db:
        notifications = await list_notifications(verify_db, user_id=user_id)
        assert notifications == []
