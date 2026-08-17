import asyncio
import uuid

from app.database.session import AsyncSessionLocal
from app.services.notification_service import create_notification


def _register(client, email: str | None = None):
    response = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Notif API User",
            "email": email or f"notif-api-{uuid.uuid4()}@example.com",
            "password": "StrongPass1",
        },
    )
    assert response.status_code == 201
    return response.json()


def _auth_headers(registration: dict) -> dict:
    return {"Authorization": f"Bearer {registration['tokens']['access_token']}"}


async def _seed_notification(user_id_str: str, *, type_: str = "TRADE_OPENED"):
    async with AsyncSessionLocal() as db:
        await create_notification(
            db,
            user_id=uuid.UUID(user_id_str),
            type=type_,
            title="Trade opened",
            message="EURUSD BUY",
        )
        await db.commit()


def test_list_notifications_requires_auth(client):
    response = client.get("/api/v1/notifications")
    assert response.status_code == 401


def test_list_notifications_returns_only_the_current_users_notifications(client):
    owner = _register(client)
    other = _register(client)

    asyncio.run(_seed_notification(owner["user"]["id"]))

    owner_response = client.get("/api/v1/notifications", headers=_auth_headers(owner))
    other_response = client.get("/api/v1/notifications", headers=_auth_headers(other))

    assert owner_response.status_code == 200
    assert other_response.status_code == 200
    assert len(owner_response.json()["notifications"]) == 1
    assert owner_response.json()["unread_count"] == 1
    assert len(other_response.json()["notifications"]) == 0


def test_mark_read_then_mark_all_read_flow(client):
    user = _register(client)
    asyncio.run(_seed_notification(user["user"]["id"], type_="AI_PAUSED"))
    asyncio.run(_seed_notification(user["user"]["id"], type_="MT5_DISCONNECTED"))

    listing = client.get("/api/v1/notifications", headers=_auth_headers(user)).json()
    assert listing["unread_count"] == 2

    first_id = listing["notifications"][0]["id"]
    read_response = client.post(
        f"/api/v1/notifications/{first_id}/read", headers=_auth_headers(user)
    )
    assert read_response.status_code == 200
    assert read_response.json()["marked_read"] == 1

    after_one_read = client.get("/api/v1/notifications", headers=_auth_headers(user)).json()
    assert after_one_read["unread_count"] == 1

    read_all_response = client.post("/api/v1/notifications/read-all", headers=_auth_headers(user))
    assert read_all_response.json()["marked_read"] == 1

    after_all_read = client.get("/api/v1/notifications", headers=_auth_headers(user)).json()
    assert after_all_read["unread_count"] == 0


def test_marking_a_nonexistent_notification_read_returns_404(client):
    user = _register(client)
    response = client.post(
        f"/api/v1/notifications/{uuid.uuid4()}/read", headers=_auth_headers(user)
    )
    assert response.status_code == 404
