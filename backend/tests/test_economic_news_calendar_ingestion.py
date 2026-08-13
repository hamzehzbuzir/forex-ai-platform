from datetime import UTC, datetime

import pytest

from app.services import economic_news_calendar_ingestion as ingestion
from app.services.economic_news_calendar_ingestion import normalize_provider_events


def test_normalizes_supported_provider_events_and_ignores_low_impact():
    fetched_at = datetime(2026, 8, 13, 12, 0, tzinfo=UTC)
    payload = normalize_provider_events(
        [
            {
                "title": "CPI m/m",
                "country": "USD",
                "date": "2026-08-13T08:30:00-04:00",
                "impact": "High",
            },
            {
                "title": "Minor release",
                "country": "EUR",
                "date": "2026-08-13T10:00:00+02:00",
                "impact": "Low",
            },
        ],
        fetched_at=fetched_at,
    )

    assert len(payload["events"]) == 1
    assert payload["events"][0]["currency"] == "USD"
    assert payload["events"][0]["impact"] == "HIGH"
    assert payload["events"][0]["starts_at"] == "2026-08-13T12:30:00Z"


def test_rejects_empty_or_unusable_provider_response():
    with pytest.raises(ValueError, match="no HIGH or MEDIUM"):
        normalize_provider_events([], fetched_at=datetime.now(UTC))


def test_provider_failure_uses_only_a_valid_local_calendar(tmp_path, monkeypatch):
    path = tmp_path / "calendar.json"
    path.write_text(
        """{
          "generated_at": "2026-08-13T12:00:00Z",
          "valid_until": "2099-08-15T02:00:00Z",
          "events": [{
            "id": "usd-cpi",
            "title": "CPI",
            "currency": "USD",
            "impact": "HIGH",
            "starts_at": "2099-08-14T12:30:00Z"
          }]
        }""",
        encoding="utf-8",
    )

    def fail_refresh(*args, **kwargs):
        raise OSError("temporary provider limit")

    monkeypatch.setattr(ingestion, "refresh_calendar", fail_refresh)
    payload, refreshed, warning = ingestion.refresh_or_use_valid_calendar(path)

    assert refreshed is False
    assert payload["events"][0]["id"] == "usd-cpi"
    assert "OSError" in str(warning)


def test_provider_failure_rejects_a_stale_local_calendar(tmp_path, monkeypatch):
    path = tmp_path / "calendar.json"
    path.write_text(
        '{"valid_until":"2020-01-01T00:00:00Z","events":[]}',
        encoding="utf-8",
    )

    monkeypatch.setattr(
        ingestion,
        "refresh_calendar",
        lambda *args, **kwargs: (_ for _ in ()).throw(OSError("offline")),
    )

    with pytest.raises(RuntimeError, match="no valid local fallback"):
        ingestion.refresh_or_use_valid_calendar(path)
