"""The live runner loop drives the calendar refresh scheduler.

run_live is exercised with every broker, database and network dependency
replaced by fakes; nothing here touches MT5, PostgreSQL or the provider.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from functools import partial
from types import SimpleNamespace

import pytest

import scripts.ai_demo_learning_runner as runner
from app.services.economic_news_calendar_refresh import EconomicCalendarRefreshScheduler
from app.services.economic_news_guard import EconomicNewsGuard


class StopLoop(Exception):
    pass


class LoopLimit(BaseException):
    """Escapes the runner's `except Exception` around watcher.poll."""


MAX_POLLS = 20


def write_calendar(path, *, generated_at: datetime, valid_until: datetime) -> None:
    path.write_text(
        json.dumps(
            {
                "generated_at": generated_at.isoformat(),
                "valid_until": valid_until.isoformat(),
                "events": [],
            }
        ),
        encoding="utf-8",
    )


class FakeWatcher:
    def __init__(self, *, events_per_poll, **kwargs) -> None:
        self.events_per_poll = events_per_poll
        self.polls = 0

    def prime(self) -> None:
        pass

    def poll(self):
        self.polls += 1
        if self.polls > MAX_POLLS:
            # A broken runner loop fails the test instead of hanging it.
            raise LoopLimit(f"runner looped {MAX_POLLS} times without stopping")
        return list(self.events_per_poll)


@pytest.fixture
def live_runner(monkeypatch):
    """run_live with fakes for every external dependency."""

    account_info = {
        "account_id": uuid.uuid4(),
        "user_id": uuid.uuid4(),
        "login": 12345678,
        "server": "Fake-Demo",
        "currency": "USD",
        "plan": "pro",
    }
    state = SimpleNamespace(watcher=None, events_per_poll=[], scanned=[])

    async def fake_load_demo_account():
        return account_info

    async def fake_recover_existing_ai_trades(**kwargs):
        return 0

    async def fake_app_live_snapshot_loop(**kwargs):
        return None

    async def fake_mt5_to_thread(func, *args, **kwargs):
        return func(*args, **kwargs)

    def fake_watcher(**kwargs):
        state.watcher = FakeWatcher(events_per_poll=state.events_per_poll, **kwargs)
        return state.watcher

    async def fake_scan_symbol(*, symbol, **kwargs):
        state.scanned.append(symbol)
        raise StopLoop("scan reached")

    monkeypatch.setenv("ALLOW_DEMO_ORDERS", "true")
    monkeypatch.setattr(runner, "POLL_SECONDS", 0)
    monkeypatch.setattr(
        runner,
        "refresh_or_use_valid_calendar",
        lambda path: ({"events": [], "valid_until": "2099-01-01T00:00:00Z"}, True, None),
    )
    monkeypatch.setattr(runner, "load_demo_account", fake_load_demo_account)
    monkeypatch.setattr(runner, "ensure_terminal_identity", lambda **kwargs: None)
    monkeypatch.setattr(runner, "NewClosedCandleWatcher", fake_watcher)
    monkeypatch.setattr(runner, "mt5_to_thread", fake_mt5_to_thread)
    monkeypatch.setattr(runner, "recover_existing_ai_trades", fake_recover_existing_ai_trades)
    monkeypatch.setattr(runner, "app_live_snapshot_loop", fake_app_live_snapshot_loop)
    monkeypatch.setattr(runner, "scan_symbol", fake_scan_symbol)

    return SimpleNamespace(account_info=account_info, state=state, monkeypatch=monkeypatch)


def schedule_one_eurusd_candle(live_runner):
    """One scheduled H1 close for EURUSD on every poll, open to one strategy."""

    monkeypatch = live_runner.monkeypatch
    position_reads = []

    def fake_open_positions_state(**kwargs):
        position_reads.append(kwargs)
        if len(position_reads) > 1:
            raise StopLoop("second scheduled cycle")
        return {"foreign_count": 0, "total": 0, "ai_count": 0, "symbols": []}

    async def fake_max_open_positions():
        return 1

    schedule = SimpleNamespace(strategy_name="trend_following")
    monkeypatch.setattr(runner, "strategies_due_for", lambda timeframe, symbol=None: (schedule,))
    monkeypatch.setattr(
        runner,
        "strategy_access_decision",
        lambda **kwargs: SimpleNamespace(allowed=True, reason_code="OK", message=""),
    )
    monkeypatch.setattr(runner, "read_open_positions_state", fake_open_positions_state)
    monkeypatch.setattr(runner, "load_dynamic_max_open_positions", fake_max_open_positions)
    live_runner.state.events_per_poll.append(SimpleNamespace(symbol="EURUSD", timeframe="h1"))


async def test_run_live_ticks_the_calendar_scheduler_every_loop(live_runner):
    class CountingScheduler:
        notifier = None

        def __init__(self) -> None:
            self.ticks = 0

        def describe(self) -> str:
            return "fake"

        async def tick(self) -> None:
            self.ticks += 1
            if self.ticks == 4:
                raise StopLoop("enough loops")

        def report_block(self, symbol, decision) -> None:
            raise AssertionError("no trade was attempted")

    scheduler = CountingScheduler()
    live_runner.monkeypatch.setattr(runner, "NEWS_CALENDAR_REFRESH", scheduler)

    with pytest.raises(StopLoop, match="enough loops"):
        await runner.run_live()

    assert scheduler.ticks == 4
    assert live_runner.state.watcher.polls == 3  # one per completed loop
    assert isinstance(scheduler.notifier, partial)
    assert scheduler.notifier.func is runner.notify_account_owner
    assert scheduler.notifier.args == (live_runner.account_info,)


async def test_stale_calendar_blocks_the_scan_loudly_when_refresh_fails(live_runner, tmp_path):
    now = datetime.now(UTC)
    path = tmp_path / "economic_calendar.json"
    write_calendar(path, generated_at=now - timedelta(days=4), valid_until=now - timedelta(hours=1))
    fetch_calls = []

    def failing_fetcher(destination, *, timeout_seconds):
        fetch_calls.append(destination)
        raise OSError("provider offline")

    logs: list[str] = []
    scheduler = EconomicCalendarRefreshScheduler(path, fetcher=failing_fetcher, log=logs.append)
    notified = []

    async def fake_notify(account_info, **notification):
        notified.append(notification["type"])

    live_runner.monkeypatch.setattr(runner, "notify_account_owner", fake_notify)
    live_runner.monkeypatch.setattr(runner, "NEWS_CALENDAR_REFRESH", scheduler)
    live_runner.monkeypatch.setattr(runner, "NEWS_GUARD", EconomicNewsGuard(path))
    schedule_one_eurusd_candle(live_runner)

    with pytest.raises(StopLoop, match="second scheduled cycle"):
        await runner.run_live()

    assert len(fetch_calls) == 1  # second loop is inside the retry backoff
    assert live_runner.state.scanned == []  # fail-closed: never scanned, never traded
    assert any(line.startswith("!!! [EURUSD] TRADE BLOCKED") for line in logs)
    assert any("EVERY NEW TRADE REFUSED" in line for line in logs)
    assert notified == ["AI_PAUSED"]


async def test_refresh_inside_the_loop_unblocks_a_stale_calendar(live_runner, tmp_path):
    now = datetime.now(UTC)
    path = tmp_path / "economic_calendar.json"
    write_calendar(path, generated_at=now - timedelta(days=4), valid_until=now - timedelta(hours=1))

    def fresh_fetcher(destination, *, timeout_seconds):
        fetched_at = datetime.now(UTC)
        write_calendar(
            destination,
            generated_at=fetched_at,
            valid_until=fetched_at + timedelta(days=3),
        )
        return {"events": []}

    scheduler = EconomicCalendarRefreshScheduler(path, fetcher=fresh_fetcher, log=lambda line: None)
    live_runner.monkeypatch.setattr(runner, "NEWS_CALENDAR_REFRESH", scheduler)
    live_runner.monkeypatch.setattr(runner, "NEWS_GUARD", EconomicNewsGuard(path))
    schedule_one_eurusd_candle(live_runner)

    with pytest.raises(StopLoop, match="scan reached"):
        await runner.run_live()

    assert live_runner.state.scanned == ["EURUSD"]


def test_runner_scheduler_watches_the_guard_calendar():
    assert runner.NEWS_CALENDAR_REFRESH.calendar_path == runner.NEWS_GUARD.calendar_path
