from __future__ import annotations

import uuid

from app.core.enums import TradingMode
from app.database.session import AsyncSessionLocal
from app.models.mt5_account import MT5Account
from app.models.user import User


def _register(client) -> dict:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Notif Route Test",
            "email": f"notif-route-{uuid.uuid4()}@example.com",
            "password": "StrongPass1",
        },
    )
    assert response.status_code == 201
    return response.json()


def _auth_headers(registration: dict) -> dict:
    return {"Authorization": f"Bearer {registration['tokens']['access_token']}"}


async def _create_account(user_id: str, *, ai_trading_enabled: bool = True) -> str:
    async with AsyncSessionLocal() as db:
        account = MT5Account(
            user_id=uuid.UUID(user_id),
            account_name="Notif Test Account",
            broker_name="Test Broker",
            server_name="Test-Server",
            encrypted_account_number="fake-blob",
            account_fingerprint=f"notif-fp-{uuid.uuid4()}",
            trading_mode=TradingMode.DEMO,
            ai_trading_enabled=ai_trading_enabled,
        )
        db.add(account)
        await db.commit()
        return str(account.id)


def _unread_types(client, user) -> list[str]:
    listing = client.get("/api/v1/notifications", headers=_auth_headers(user)).json()
    return [n["type"] for n in listing["notifications"]]


def test_disconnect_fires_mt5_disconnected_notification(client):
    import asyncio

    user = _register(client)
    account_id = asyncio.run(_create_account(user["user"]["id"]))

    response = client.post(
        f"/api/v1/mt5-accounts/{account_id}/disconnect", headers=_auth_headers(user)
    )
    assert response.status_code == 200

    assert "MT5_DISCONNECTED" in _unread_types(client, user)


def test_disabling_ai_trading_fires_ai_paused_notification(client):
    import asyncio

    user = _register(client)
    account_id = asyncio.run(_create_account(user["user"]["id"], ai_trading_enabled=True))

    response = client.patch(
        f"/api/v1/mt5-accounts/{account_id}",
        json={"ai_trading_enabled": False},
        headers=_auth_headers(user),
    )
    assert response.status_code == 200

    assert "AI_PAUSED" in _unread_types(client, user)


def test_enabling_ai_trading_fires_ai_resumed_notification(client):
    import asyncio

    user = _register(client)
    account_id = asyncio.run(_create_account(user["user"]["id"], ai_trading_enabled=False))

    response = client.patch(
        f"/api/v1/mt5-accounts/{account_id}",
        json={"ai_trading_enabled": True},
        headers=_auth_headers(user),
    )
    assert response.status_code == 200

    assert "AI_RESUMED" in _unread_types(client, user)


def test_updating_unrelated_fields_does_not_fire_ai_notifications(client):
    import asyncio

    user = _register(client)
    account_id = asyncio.run(_create_account(user["user"]["id"], ai_trading_enabled=True))

    response = client.patch(
        f"/api/v1/mt5-accounts/{account_id}",
        json={"account_name": "Renamed Account"},
        headers=_auth_headers(user),
    )
    assert response.status_code == 200

    types = _unread_types(client, user)
    assert "AI_PAUSED" not in types
    assert "AI_RESUMED" not in types


def test_setting_ai_trading_to_the_same_value_does_not_fire_a_notification(client):
    import asyncio

    user = _register(client)
    account_id = asyncio.run(_create_account(user["user"]["id"], ai_trading_enabled=True))

    response = client.patch(
        f"/api/v1/mt5-accounts/{account_id}",
        json={"ai_trading_enabled": True},
        headers=_auth_headers(user),
    )
    assert response.status_code == 200

    assert _unread_types(client, user) == []
