from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from app.services.economic_news_guard import EconomicNewsGuard


def write_calendar(path, *, now: datetime, events: list[dict], stale: bool = False) -> None:
    valid_until = now - timedelta(minutes=1) if stale else now + timedelta(hours=12)
    path.write_text(
        json.dumps(
            {
                "generated_at": now.isoformat(),
                "valid_until": valid_until.isoformat(),
                "events": events,
            }
        ),
        encoding="utf-8",
    )


def test_missing_calendar_blocks_trading(tmp_path):
    decision = EconomicNewsGuard(tmp_path / "missing.json").evaluate(symbol="EURUSD")
    assert decision.allowed is False
    assert decision.reason_code == "NEWS_CALENDAR_UNAVAILABLE"


def test_stale_calendar_blocks_trading(tmp_path):
    now = datetime(2026, 8, 12, 12, 0, tzinfo=UTC)
    path = tmp_path / "calendar.json"
    write_calendar(path, now=now, events=[], stale=True)

    decision = EconomicNewsGuard(path).evaluate(symbol="EURUSD", now=now)
    assert decision.allowed is False
    assert decision.reason_code == "NEWS_CALENDAR_STALE"


def test_high_impact_usd_event_blocks_forex_and_gold(tmp_path):
    now = datetime(2026, 8, 12, 12, 0, tzinfo=UTC)
    path = tmp_path / "calendar.json"
    write_calendar(
        path,
        now=now,
        events=[
            {
                "id": "us-cpi",
                "title": "US CPI",
                "currency": "USD",
                "impact": "HIGH",
                "starts_at": (now + timedelta(minutes=20)).isoformat(),
            }
        ],
    )
    guard = EconomicNewsGuard(path)

    assert guard.evaluate(symbol="EURUSD", now=now).allowed is False
    assert guard.evaluate(symbol="XAUUSD", now=now).allowed is False
    assert guard.evaluate(symbol="EURGBP", now=now).allowed is True


def test_event_outside_window_does_not_block(tmp_path):
    now = datetime(2026, 8, 12, 12, 0, tzinfo=UTC)
    path = tmp_path / "calendar.json"
    write_calendar(
        path,
        now=now,
        events=[
            {
                "id": "us-cpi",
                "title": "US CPI",
                "currency": "USD",
                "impact": "HIGH",
                "starts_at": (now + timedelta(hours=3)).isoformat(),
            }
        ],
    )

    assert EconomicNewsGuard(path).evaluate(symbol="EURUSD", now=now).allowed is True


def test_manual_halt_blocks_even_with_fresh_calendar(tmp_path):
    now = datetime(2026, 8, 12, 12, 0, tzinfo=UTC)
    path = tmp_path / "calendar.json"
    write_calendar(path, now=now, events=[])

    decision = EconomicNewsGuard(path, manual_halt=True).evaluate(symbol="EURUSD", now=now)
    assert decision.allowed is False
    assert decision.reason_code == "NEWS_MANUAL_HALT"
