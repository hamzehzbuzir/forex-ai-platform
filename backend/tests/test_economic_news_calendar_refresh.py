from __future__ import annotations

import asyncio
import json
import threading
import time
from datetime import UTC, datetime, timedelta

import pytest

from app.services.economic_news_calendar_refresh import (
    CalendarRefreshSettings,
    EconomicCalendarRefreshScheduler,
)
from app.services.economic_news_guard import EconomicNewsGuard, NewsGuardDecision

START = datetime(2026, 11, 6, 12, 0, tzinfo=UTC)

ENV_NAMES = (
    "FOREXAI_NEWS_REFRESH_INTERVAL_HOURS",
    "FOREXAI_NEWS_REFRESH_LEAD_HOURS",
    "FOREXAI_NEWS_REFRESH_MIN_SPACING_MINUTES",
    "FOREXAI_NEWS_REFRESH_TIMEOUT_SECONDS",
    "FOREXAI_NEWS_REFRESH_RETRY_INITIAL_SECONDS",
    "FOREXAI_NEWS_REFRESH_RETRY_MAX_SECONDS",
)


def iso(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def write_calendar(path, *, generated_at: datetime, valid_until: datetime) -> None:
    path.write_text(
        json.dumps(
            {
                "generated_at": iso(generated_at),
                "valid_until": iso(valid_until),
                "source": "test",
                "events": [
                    {
                        "id": "us-cpi",
                        "title": "CPI m/m",
                        "currency": "USD",
                        "impact": "HIGH",
                        "starts_at": iso(valid_until - timedelta(hours=12)),
                    }
                ],
            }
        ),
        encoding="utf-8",
    )


class FakeClock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)


class FakeFetcher:
    """Stands in for refresh_calendar: writes a fresh calendar or raises."""

    def __init__(self, clock: FakeClock, *, valid_for: timedelta = timedelta(days=3)) -> None:
        self.clock = clock
        self.valid_for = valid_for
        self.calls: list[float] = []
        self.failures: list[Exception] = []

    def __call__(self, path, *, timeout_seconds: float):
        self.calls.append(timeout_seconds)
        if self.failures:
            raise self.failures.pop(0)
        now = self.clock()
        write_calendar(path, generated_at=now, valid_until=now + self.valid_for)
        return json.loads(path.read_text(encoding="utf-8"))


class FakeNotifier:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def __call__(self, **notification) -> None:
        self.sent.append(notification)


def make_scheduler(tmp_path, *, settings=None, fetcher=None, notifier=None, clock=None):
    clock = clock or FakeClock(START)
    fetcher = fetcher or FakeFetcher(clock)
    logs: list[str] = []
    scheduler = EconomicCalendarRefreshScheduler(
        tmp_path / "economic_calendar.json",
        settings=settings or CalendarRefreshSettings(),
        fetcher=fetcher,
        clock=clock,
        notifier=notifier,
        log=logs.append,
    )
    return scheduler, clock, fetcher, logs


def guard_reason(scheduler, clock) -> str:
    return EconomicNewsGuard(scheduler.calendar_path).evaluate(
        symbol="EURUSD", now=clock()
    ).reason_code


# ----------------------------------------------------------------- settings


def test_settings_default_to_safe_values(monkeypatch):
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)

    settings = CalendarRefreshSettings.from_env()

    assert settings == CalendarRefreshSettings()
    assert settings.interval == timedelta(hours=6)
    assert settings.lead_time == timedelta(hours=12)
    assert settings.min_spacing == timedelta(hours=1)
    assert settings.timeout_seconds == 10
    assert settings.deadline_seconds == 20
    assert settings.retry_initial == timedelta(minutes=1)
    assert settings.retry_max == timedelta(minutes=30)


def test_settings_follow_env_and_reject_unsafe_values(monkeypatch):
    monkeypatch.setenv("FOREXAI_NEWS_REFRESH_INTERVAL_HOURS", "3")
    monkeypatch.setenv("FOREXAI_NEWS_REFRESH_LEAD_HOURS", "24")
    monkeypatch.setenv("FOREXAI_NEWS_REFRESH_MIN_SPACING_MINUTES", "15")
    monkeypatch.setenv("FOREXAI_NEWS_REFRESH_TIMEOUT_SECONDS", "5")
    monkeypatch.setenv("FOREXAI_NEWS_REFRESH_RETRY_INITIAL_SECONDS", "30")
    monkeypatch.setenv("FOREXAI_NEWS_REFRESH_RETRY_MAX_SECONDS", "600")

    settings = CalendarRefreshSettings.from_env()
    assert settings.interval == timedelta(hours=3)
    assert settings.lead_time == timedelta(hours=24)
    assert settings.min_spacing == timedelta(minutes=15)
    assert settings.timeout_seconds == 5
    assert settings.retry_initial == timedelta(seconds=30)
    assert settings.retry_max == timedelta(seconds=600)

    monkeypatch.setenv("FOREXAI_NEWS_REFRESH_INTERVAL_HOURS", "0.001")  # would hammer
    monkeypatch.setenv("FOREXAI_NEWS_REFRESH_LEAD_HOURS", "-4")
    monkeypatch.setenv("FOREXAI_NEWS_REFRESH_MIN_SPACING_MINUTES", "soon")
    monkeypatch.setenv("FOREXAI_NEWS_REFRESH_TIMEOUT_SECONDS", "900")  # would stall
    monkeypatch.setenv("FOREXAI_NEWS_REFRESH_RETRY_INITIAL_SECONDS", "nan")
    monkeypatch.setenv("FOREXAI_NEWS_REFRESH_RETRY_MAX_SECONDS", "20")  # below initial

    settings = CalendarRefreshSettings.from_env()
    assert settings.interval == timedelta(minutes=15)
    assert settings.lead_time == timedelta(hours=12)
    assert settings.min_spacing == timedelta(hours=1)
    assert settings.timeout_seconds == 30
    assert settings.retry_initial == timedelta(seconds=60)
    assert settings.retry_max == timedelta(seconds=60)


# ------------------------------------------------------------ due / not due


async def test_fresh_calendar_is_not_refreshed(tmp_path):
    scheduler, clock, fetcher, _ = make_scheduler(tmp_path)
    write_calendar(
        scheduler.calendar_path,
        generated_at=START - timedelta(hours=1),
        valid_until=START + timedelta(days=3),
    )

    assert scheduler.refresh_reason() is None
    assert await scheduler.tick() is None
    assert fetcher.calls == []


async def test_refresh_is_due_on_the_interval(tmp_path):
    scheduler, clock, fetcher, logs = make_scheduler(tmp_path)
    write_calendar(
        scheduler.calendar_path,
        generated_at=START - timedelta(hours=5, minutes=59),
        valid_until=START + timedelta(days=3),
    )
    assert scheduler.refresh_reason() is None

    clock.advance(minutes=1)
    attempt = await scheduler.tick()

    assert attempt is not None and attempt.succeeded and attempt.reason == "interval"
    assert fetcher.calls == [10.0]
    assert any("Economic calendar refreshed (interval)" in line for line in logs)
    assert scheduler.refresh_reason() is None


async def test_refresh_is_due_inside_the_lead_time_before_expiry(tmp_path):
    scheduler, clock, fetcher, _ = make_scheduler(tmp_path)
    write_calendar(
        scheduler.calendar_path,
        generated_at=START - timedelta(hours=2),
        valid_until=START + timedelta(hours=12, minutes=1),
    )
    assert scheduler.refresh_reason() is None

    clock.advance(minutes=1)
    attempt = await scheduler.tick()

    assert attempt is not None and attempt.succeeded and attempt.reason == "lead_time"
    # The next calendar is in place before the old one would have expired.
    clock.advance(hours=12, minutes=30)
    assert guard_reason(scheduler, clock) != "NEWS_CALENDAR_STALE"


async def test_lead_time_refreshes_are_spaced_when_validity_cannot_grow(tmp_path):
    # After the week's last event a refresh yields valid_until = now + 12 h,
    # which is already inside the lead time. It must not refetch every loop.
    clock = FakeClock(START)
    fetcher = FakeFetcher(clock, valid_for=timedelta(hours=12))
    scheduler, _, _, _ = make_scheduler(tmp_path, clock=clock, fetcher=fetcher)
    write_calendar(
        scheduler.calendar_path,
        generated_at=START - timedelta(hours=2),
        valid_until=START + timedelta(hours=11),
    )

    assert (await scheduler.tick()).reason == "lead_time"
    for _ in range(5):
        clock.advance(minutes=10)
        assert await scheduler.tick() is None
    clock.advance(minutes=10)  # one hour since the last refresh
    assert (await scheduler.tick()).reason == "lead_time"
    assert len(fetcher.calls) == 2


async def test_stale_or_missing_calendar_is_refreshed_immediately(tmp_path):
    scheduler, clock, fetcher, _ = make_scheduler(tmp_path)
    assert scheduler.refresh_reason() == "unavailable"

    write_calendar(
        scheduler.calendar_path,
        generated_at=START - timedelta(minutes=5),
        valid_until=START - timedelta(seconds=1),
    )
    assert scheduler.refresh_reason() == "stale"

    scheduler.calendar_path.write_text("{not json", encoding="utf-8")
    assert scheduler.refresh_reason() == "unavailable"


# -------------------------------------------------------- failure and retry


async def test_failed_refresh_retries_with_exponential_backoff(tmp_path):
    scheduler, clock, fetcher, logs = make_scheduler(tmp_path)
    write_calendar(
        scheduler.calendar_path,
        generated_at=START - timedelta(hours=6),
        valid_until=START + timedelta(days=1),
    )
    fetcher.failures = [OSError("provider limit"), OSError("provider limit")]

    first = await scheduler.tick()
    assert first is not None and not first.succeeded and "OSError" in first.error
    assert scheduler.consecutive_failures == 1
    assert scheduler.next_retry_at == START + timedelta(minutes=1)
    assert any("refresh FAILED (interval)" in line for line in logs)
    assert any("still valid until" in line for line in logs)

    clock.advance(seconds=59)
    assert await scheduler.tick() is None
    assert len(fetcher.calls) == 1

    clock.advance(seconds=1)
    second = await scheduler.tick()
    assert second is not None and not second.succeeded
    assert scheduler.next_retry_at == clock() + timedelta(minutes=2)

    clock.advance(minutes=2)
    third = await scheduler.tick()
    assert third is not None and third.succeeded
    assert scheduler.consecutive_failures == 0
    assert scheduler.next_retry_at is None
    assert len(fetcher.calls) == 3


async def test_backoff_is_capped(tmp_path):
    settings = CalendarRefreshSettings(
        retry_initial=timedelta(minutes=1), retry_max=timedelta(minutes=5)
    )
    scheduler, clock, fetcher, _ = make_scheduler(tmp_path, settings=settings)
    fetcher.failures = [OSError("offline")] * 8

    delays = []
    for _ in range(8):
        attempt = await scheduler.tick()
        assert attempt is not None and not attempt.succeeded
        delays.append(scheduler.next_retry_at - clock())
        clock.now = scheduler.next_retry_at

    assert [delay.total_seconds() / 60 for delay in delays] == [1, 2, 4, 5, 5, 5, 5, 5]


async def test_refresh_that_leaves_no_valid_calendar_counts_as_failure(tmp_path):
    def silent_fetcher(path, *, timeout_seconds):
        return {"events": []}

    scheduler, clock, _, _ = make_scheduler(tmp_path, fetcher=silent_fetcher)
    write_calendar(
        scheduler.calendar_path,
        generated_at=START - timedelta(days=4),
        valid_until=START - timedelta(hours=1),
    )

    attempt = await scheduler.tick()

    assert attempt is not None and not attempt.succeeded
    assert "NEWS_CALENDAR_STALE" in attempt.error
    assert scheduler.next_retry_at == START + timedelta(minutes=1)


async def test_hung_fetch_is_cut_off_and_never_doubled(tmp_path):
    release = threading.Event()
    calls: list[float] = []
    clock = FakeClock(START)

    def hanging_fetcher(path, *, timeout_seconds):
        calls.append(timeout_seconds)
        release.wait(10)
        now = clock()
        write_calendar(path, generated_at=now, valid_until=now + timedelta(days=3))
        return {"events": []}

    settings = CalendarRefreshSettings(timeout_seconds=0.05)
    scheduler, _, _, logs = make_scheduler(
        tmp_path, settings=settings, fetcher=hanging_fetcher, clock=clock
    )
    write_calendar(
        scheduler.calendar_path,
        generated_at=START - timedelta(hours=7),
        valid_until=START + timedelta(days=1),
    )

    try:
        started = time.monotonic()
        attempt = await scheduler.tick()
        assert time.monotonic() - started < 2
        assert attempt is not None and not attempt.succeeded
        assert "TimeoutError" in attempt.error

        # Retry time has come, but the first fetch still holds the file.
        clock.advance(minutes=5)
        assert await scheduler.tick() is None
        assert len(calls) == 1
    finally:
        release.set()

    for _ in range(200):
        if scheduler._inflight is not None and scheduler._inflight.done():
            break
        await asyncio.sleep(0.01)

    assert await scheduler.tick() is None
    assert scheduler.consecutive_failures == 0
    assert any("timed out has since completed" in line for line in logs)
    assert len(calls) == 1


# ------------------------------------------------ fail-closed trading state


async def test_stale_calendar_blocks_trading_until_a_refresh_succeeds(tmp_path):
    notifier = FakeNotifier()
    scheduler, clock, fetcher, logs = make_scheduler(tmp_path, notifier=notifier)
    write_calendar(
        scheduler.calendar_path,
        generated_at=START - timedelta(hours=6),
        valid_until=START + timedelta(minutes=1),
    )
    fetcher.failures = [OSError("offline")] * 3

    # The refresh keeps failing while the calendar runs out.
    await scheduler.tick()
    before = scheduler.calendar_path.read_text(encoding="utf-8")
    clock.advance(minutes=2)
    await scheduler.tick()

    assert guard_reason(scheduler, clock) == "NEWS_CALENDAR_STALE"
    assert scheduler.calendar_path.read_text(encoding="utf-8") == before
    assert scheduler.blocked_reason == "NEWS_CALENDAR_STALE"
    assert any("EVERY NEW TRADE REFUSED" in line for line in logs)
    assert [item["type"] for item in notifier.sent] == ["AI_PAUSED"]
    assert notifier.sent[0]["metadata"]["reason_code"] == "NEWS_CALENDAR_STALE"

    clock.advance(minutes=2)
    await scheduler.tick()  # third failure, still fail-closed
    assert guard_reason(scheduler, clock) == "NEWS_CALENDAR_STALE"

    clock.now = scheduler.next_retry_at
    attempt = await scheduler.tick()

    assert attempt is not None and attempt.succeeded and attempt.reason == "stale"
    assert guard_reason(scheduler, clock) == "NEWS_CLEAR"
    assert scheduler.blocked_reason is None
    assert [item["type"] for item in notifier.sent] == ["AI_PAUSED", "AI_RESUMED"]
    assert any("Economic calendar restored" in line for line in logs)


async def test_block_banner_repeats_but_notification_is_sent_once(tmp_path):
    notifier = FakeNotifier()
    scheduler, clock, fetcher, logs = make_scheduler(tmp_path, notifier=notifier)
    fetcher.failures = [OSError("offline")] * 50

    def banners() -> int:
        return sum("EVERY NEW TRADE REFUSED" in line for line in logs)

    await scheduler.tick()
    assert banners() == 1
    for _ in range(4):
        clock.advance(minutes=1)
        await scheduler.tick()
    assert banners() == 1
    clock.advance(minutes=1)
    await scheduler.tick()
    assert banners() == 2
    assert len(notifier.sent) == 1
    assert notifier.sent[0]["metadata"]["reason_code"] == "NEWS_CALENDAR_UNAVAILABLE"


def test_report_block_is_loud_only_for_calendar_blocks(tmp_path):
    scheduler, _, _, logs = make_scheduler(tmp_path)

    scheduler.report_block(
        "eurusd",
        NewsGuardDecision(
            allowed=False,
            reason_code="NEWS_HIGH_IMPACT_WINDOW",
            message="USD CPI",
        ),
    )
    assert logs == []

    scheduler.report_block(
        "eurusd",
        NewsGuardDecision(
            allowed=False,
            reason_code="NEWS_CALENDAR_STALE",
            message="Economic calendar is stale; trading remains blocked.",
        ),
    )
    assert len(logs) == 1
    assert logs[0].startswith("!!! [EURUSD] TRADE BLOCKED - ECONOMIC CALENDAR")
    assert "NEWS_CALENDAR_STALE" in logs[0]


async def test_tick_contains_fetcher_and_notifier_errors(tmp_path):
    async def broken_notifier(**notification):
        raise RuntimeError("database down")

    def broken_fetcher(path, *, timeout_seconds):
        raise ValueError("Provider returned no HIGH or MEDIUM economic events.")

    scheduler, _, _, logs = make_scheduler(
        tmp_path, fetcher=broken_fetcher, notifier=broken_notifier
    )

    attempt = await scheduler.tick()

    assert attempt is not None and not attempt.succeeded
    assert "ValueError" in attempt.error
    assert any("notification failed: RuntimeError" in line for line in logs)
    assert scheduler.blocked_reason == "NEWS_CALENDAR_UNAVAILABLE"


@pytest.mark.parametrize("payload", ["[]", '{"valid_until": 5, "events": []}'])
def test_unusable_calendar_file_reads_as_unavailable(tmp_path, payload):
    scheduler, _, _, _ = make_scheduler(tmp_path)
    scheduler.calendar_path.write_text(payload, encoding="utf-8")

    assert scheduler.refresh_reason() == "unavailable"
