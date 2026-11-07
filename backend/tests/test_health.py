from app.core.config import settings


def test_health_keeps_existing_fields_and_reports_connector_available(
    client,
    monkeypatch,
):
    monkeypatch.setattr(settings, "mt5_connector_mode", "mock")

    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "READY",
        "database": "CONNECTED",
        "environment": settings.app_env,
        "mt5_connect_available": True,
    }


def test_health_reports_connector_unavailable_when_disabled(
    client,
    monkeypatch,
):
    monkeypatch.setattr(settings, "mt5_connector_mode", "disabled")

    response = client.get("/api/v1/health")

    assert response.status_code == 200
    body = response.json()
    assert body["mt5_connect_available"] is False
    assert body["status"] == "READY"
    assert body["database"] == "CONNECTED"


def test_health_reports_connector_available_in_real_mode(
    client,
    monkeypatch,
):
    monkeypatch.setattr(settings, "mt5_connector_mode", "real")

    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json()["mt5_connect_available"] is True
