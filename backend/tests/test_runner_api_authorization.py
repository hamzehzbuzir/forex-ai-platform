from __future__ import annotations

import uuid

from app.core.enums import UserRole
from app.database.session import AsyncSessionLocal
from app.models.user import User


def _register(client, email: str | None = None) -> dict:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Runner Auth Test",
            "email": email or f"runner-auth-{uuid.uuid4()}@example.com",
            "password": "StrongPass1",
        },
    )
    assert response.status_code == 201
    return response.json()


def _auth_headers(registration: dict) -> dict:
    return {"Authorization": f"Bearer {registration['tokens']['access_token']}"}


async def _promote_to_admin(user_id: str) -> None:
    async with AsyncSessionLocal() as db:
        user = await db.get(User, uuid.UUID(user_id))
        user.role = UserRole.ADMIN
        await db.commit()


def test_regular_user_cannot_read_runner_status(client):
    user = _register(client)

    response = client.get("/api/v1/runner/status", headers=_auth_headers(user))

    assert response.status_code == 403


def test_regular_user_cannot_start_or_stop_the_runner(client):
    user = _register(client)

    start_response = client.post(
        "/api/v1/runner/start", json={}, headers=_auth_headers(user)
    )
    stop_response = client.post("/api/v1/runner/stop", headers=_auth_headers(user))

    assert start_response.status_code == 403
    assert stop_response.status_code == 403


def test_admin_can_read_runner_status(client):
    import asyncio

    admin = _register(client)
    asyncio.run(_promote_to_admin(admin["user"]["id"]))

    response = client.get("/api/v1/runner/status", headers=_auth_headers(admin))

    assert response.status_code == 200
    assert response.json()["running"] is False
