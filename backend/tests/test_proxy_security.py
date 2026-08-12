from app.core.config import settings


def test_production_api_rejects_direct_requests_but_keeps_health_public(
    client,
    monkeypatch,
):
    proxy_secret = "production-proxy-secret-that-is-long-enough"
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "app_proxy_secret", proxy_secret)

    direct_response = client.get("/api/v1/users/me")
    assert direct_response.status_code == 403
    assert direct_response.json() == {
        "detail": "Direct API access is not allowed."
    }

    proxied_response = client.get(
        "/api/v1/users/me",
        headers={"X-ForexAI-Proxy-Secret": proxy_secret},
    )
    assert proxied_response.status_code == 401

    health_response = client.get("/api/v1/health")
    assert health_response.status_code == 200
