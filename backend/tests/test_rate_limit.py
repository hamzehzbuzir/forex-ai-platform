from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.rate_limit import RateLimitMiddleware, RateLimitRule


def _make_client(*, rules=(), global_limit=3, global_window_seconds=60.0, clock=None) -> TestClient:
    app = FastAPI()

    @app.get("/api/v1/auth/login")
    async def login():
        return {"ok": True}

    @app.get("/api/v1/anything")
    async def anything():
        return {"ok": True}

    app.add_middleware(
        RateLimitMiddleware,
        rules=rules,
        global_limit=global_limit,
        global_window_seconds=global_window_seconds,
        clock=clock or (lambda: 0.0),
    )
    return TestClient(app)


def test_requests_within_limit_all_succeed():
    client = _make_client(global_limit=3)

    for _ in range(3):
        response = client.get("/api/v1/anything")
        assert response.status_code == 200


def test_request_beyond_limit_is_rejected_with_429_and_retry_after():
    client = _make_client(global_limit=2)

    client.get("/api/v1/anything")
    client.get("/api/v1/anything")
    response = client.get("/api/v1/anything")

    assert response.status_code == 429
    assert "Retry-After" in response.headers
    assert response.json()["detail"] == "Too many requests. Please try again later."


def test_bucket_refills_after_the_window_elapses():
    current_time = {"value": 0.0}
    client = _make_client(global_limit=1, global_window_seconds=10.0, clock=lambda: current_time["value"])

    assert client.get("/api/v1/anything").status_code == 200
    assert client.get("/api/v1/anything").status_code == 429

    current_time["value"] = 10.0
    assert client.get("/api/v1/anything").status_code == 200


def test_stricter_rule_applies_to_matching_path_prefix():
    client = _make_client(
        rules=(RateLimitRule("/api/v1/auth/login", limit=1, window_seconds=60.0),),
        global_limit=100,
    )

    assert client.get("/api/v1/auth/login").status_code == 200
    assert client.get("/api/v1/auth/login").status_code == 429
    # A different path is governed by the generous global limit, unaffected
    # by the login-specific bucket being exhausted.
    assert client.get("/api/v1/anything").status_code == 200


def test_different_client_ips_get_independent_buckets():
    client = _make_client(global_limit=1)

    first = client.get("/api/v1/anything", headers={"X-Forwarded-For": "1.1.1.1"})
    second = client.get("/api/v1/anything", headers={"X-Forwarded-For": "2.2.2.2"})

    assert first.status_code == 200
    assert second.status_code == 200


def test_disabled_middleware_never_rejects_requests():
    app = FastAPI()

    @app.get("/api/v1/anything")
    async def anything():
        return {"ok": True}

    app.add_middleware(RateLimitMiddleware, global_limit=1, enabled=False)
    client = TestClient(app)

    for _ in range(5):
        assert client.get("/api/v1/anything").status_code == 200


def test_real_app_only_enables_rate_limiting_in_production(monkeypatch):
    from app.core.config import settings
    from app.main import app as real_app

    assert settings.is_production is False

    with TestClient(real_app) as client:
        for _ in range(20):
            response = client.post(
                "/api/v1/auth/login",
                json={"email": "nobody@example.com", "password": "wrong-password"},
            )
            assert response.status_code != 429
