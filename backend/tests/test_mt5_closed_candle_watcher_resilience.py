from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.services import mt5_closed_candle_watcher as watcher_module
from app.services.mt5_closed_candle_watcher import (
    MT5ClosedCandleWatcherError,
    NewClosedCandleWatcher,
    TIMEFRAME_DELTAS,
)


class _FakeMT5:
    """Minimal stand-in for app.integrations.mt5.mt5 used by these tests."""

    def __init__(self, initialize_results: list[bool]):
        self._initialize_results = list(initialize_results)
        self.initialize_calls = 0

    def initialize(self, path=None):
        self.initialize_calls += 1
        if self._initialize_results:
            return self._initialize_results.pop(0)
        return True

    def last_error(self):
        return (1, "fake transient failure")


@pytest.fixture(autouse=True)
def _no_real_sleep(monkeypatch):
    monkeypatch.setattr(watcher_module.time, "sleep", lambda _seconds: None)


def test_initialize_retries_transient_failure_then_succeeds(monkeypatch):
    fake = _FakeMT5(initialize_results=[False, False, True])
    monkeypatch.setattr(watcher_module, "mt5", fake)

    watcher_module._initialize_with_retry(attempts=3, base_delay_seconds=0.01)

    assert fake.initialize_calls == 3


def test_initialize_raises_after_exhausting_retries(monkeypatch):
    fake = _FakeMT5(initialize_results=[False, False, False])
    monkeypatch.setattr(watcher_module, "mt5", fake)

    with pytest.raises(MT5ClosedCandleWatcherError, match="failed after 3 attempts"):
        watcher_module._initialize_with_retry(attempts=3, base_delay_seconds=0.01)

    assert fake.initialize_calls == 3


def test_stale_series_flags_overdue_symbol_timeframe():
    watcher = NewClosedCandleWatcher(symbols=["EURUSD"], timeframes=["M15"])
    watcher._primed = True

    stale_open_time = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
    watcher._last_seen = {("EURUSD", "M15"): stale_open_time}

    now = stale_open_time + TIMEFRAME_DELTAS["M15"] * 10

    overdue = watcher.stale_series(max_multiplier=3.0, now=now)

    assert ("EURUSD", "M15") in overdue
    assert overdue[("EURUSD", "M15")] == TIMEFRAME_DELTAS["M15"] * 6


def test_stale_series_does_not_flag_fresh_candle():
    watcher = NewClosedCandleWatcher(symbols=["EURUSD"], timeframes=["M15"])
    watcher._primed = True

    recent_open_time = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
    watcher._last_seen = {("EURUSD", "M15"): recent_open_time}

    now = recent_open_time + TIMEFRAME_DELTAS["M15"]

    overdue = watcher.stale_series(max_multiplier=3.0, now=now)

    assert overdue == {}


def test_stale_series_requires_priming():
    watcher = NewClosedCandleWatcher(symbols=["EURUSD"], timeframes=["M15"])

    with pytest.raises(MT5ClosedCandleWatcherError, match="must be primed"):
        watcher.stale_series()
