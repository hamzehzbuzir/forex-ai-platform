"""Keeps the economic-news calendar fresh while the demo runner stays up.

The runner refreshes the calendar once at startup. ``EconomicNewsGuard`` is
fail-closed, so a runner that outlives the calendar's ``valid_until`` would
otherwise block every trade with ``NEWS_CALENDAR_STALE`` without saying so.

This scheduler is called once per runner main-loop iteration. It only decides
*when* to fetch the next calendar; whether a trade may go ahead is still
decided by the guard, which re-reads the calendar file on every evaluation.
A failed refresh never touches the file (``refresh_calendar`` writes it
atomically, and only on success), so a stale or missing calendar keeps
blocking trading exactly as before.

Settings (all optional, invalid values fall back to the default):

``FOREXAI_NEWS_REFRESH_INTERVAL_HOURS`` (6)
    Refresh when the calendar on disk is at least this old.
``FOREXAI_NEWS_REFRESH_LEAD_HOURS`` (12)
    Refresh when ``valid_until`` is this close, so the next calendar is in
    place before the current one expires.
``FOREXAI_NEWS_REFRESH_MIN_SPACING_MINUTES`` (60)
    Minimum calendar age before a lead-time refresh. A refresh after the
    week's last event yields ``valid_until = now + 12 h``, which is already
    inside the lead time; this keeps that case to one fetch per spacing.
``FOREXAI_NEWS_REFRESH_TIMEOUT_SECONDS`` (10)
    Provider timeout. The whole refresh is also cut off at twice this.
``FOREXAI_NEWS_REFRESH_RETRY_INITIAL_SECONDS`` (60) and
``FOREXAI_NEWS_REFRESH_RETRY_MAX_SECONDS`` (1800)
    Exponential backoff after a failed refresh.
"""

from __future__ import annotations

import asyncio
import json
import math
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from app.services.economic_news_calendar_ingestion import refresh_calendar
from app.services.economic_news_guard import EconomicNewsGuard, NewsGuardDecision

CALENDAR_BLOCK_CODES = frozenset({"NEWS_CALENDAR_UNAVAILABLE", "NEWS_CALENDAR_STALE"})

# Same probe symbol refresh_or_use_valid_calendar uses: calendar validity is
# checked before any symbol-specific rule, so any supported pair works.
_PROBE_SYMBOL = "EURUSD"


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _iso(value: datetime | None) -> str:
    if value is None:
        return "unknown"
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _duration(value: timedelta) -> str:
    seconds = value.total_seconds()
    if seconds >= 3600:
        return f"{seconds / 3600:g}h"
    if seconds >= 60:
        return f"{seconds / 60:g}m"
    return f"{seconds:g}s"


def _optional_time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _env_number(name: str, default: float, *, minimum: float, maximum: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    if not math.isfinite(value) or value < 0:
        return default
    return min(max(value, minimum), maximum)


@dataclass(frozen=True)
class CalendarTimes:
    generated_at: datetime | None
    valid_until: datetime | None


def read_calendar_times(path: str | Path) -> CalendarTimes:
    """``generated_at``/``valid_until`` of the calendar file, ``None`` if unreadable."""

    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return CalendarTimes(generated_at=None, valid_until=None)
    if not isinstance(payload, dict):
        return CalendarTimes(generated_at=None, valid_until=None)
    return CalendarTimes(
        generated_at=_optional_time(payload.get("generated_at")),
        valid_until=_optional_time(payload.get("valid_until")),
    )


@dataclass(frozen=True)
class CalendarRefreshSettings:
    interval: timedelta = timedelta(hours=6)
    lead_time: timedelta = timedelta(hours=12)
    min_spacing: timedelta = timedelta(hours=1)
    timeout_seconds: float = 10.0
    retry_initial: timedelta = timedelta(minutes=1)
    retry_max: timedelta = timedelta(minutes=30)
    # How often the "trading blocked" banner repeats while the calendar stays bad.
    block_reminder: timedelta = timedelta(minutes=5)

    @classmethod
    def from_env(cls) -> CalendarRefreshSettings:
        retry_initial = _env_number(
            "FOREXAI_NEWS_REFRESH_RETRY_INITIAL_SECONDS", 60, minimum=10, maximum=3600
        )
        retry_max = _env_number(
            "FOREXAI_NEWS_REFRESH_RETRY_MAX_SECONDS", 1800, minimum=10, maximum=6 * 3600
        )
        return cls(
            interval=timedelta(
                hours=_env_number(
                    "FOREXAI_NEWS_REFRESH_INTERVAL_HOURS", 6, minimum=0.25, maximum=168
                )
            ),
            lead_time=timedelta(
                hours=_env_number("FOREXAI_NEWS_REFRESH_LEAD_HOURS", 12, minimum=0, maximum=168)
            ),
            min_spacing=timedelta(
                minutes=_env_number(
                    "FOREXAI_NEWS_REFRESH_MIN_SPACING_MINUTES", 60, minimum=5, maximum=1440
                )
            ),
            timeout_seconds=_env_number(
                "FOREXAI_NEWS_REFRESH_TIMEOUT_SECONDS", 10, minimum=1, maximum=30
            ),
            retry_initial=timedelta(seconds=retry_initial),
            retry_max=timedelta(seconds=max(retry_initial, retry_max)),
        )

    @property
    def deadline_seconds(self) -> float:
        # urlopen applies its timeout per socket operation (connect, then each
        # read), so the refresh as a whole gets its own hard ceiling.
        return self.timeout_seconds * 2


@dataclass(frozen=True)
class RefreshAttempt:
    reason: str
    succeeded: bool
    error: str | None = None


Fetcher = Callable[..., Any]
Notifier = Callable[..., Awaitable[Any]]


class EconomicCalendarRefreshScheduler:
    """Refreshes the calendar on a lead time and an interval, with backoff.

    ``fetcher(path, timeout_seconds=...)`` must write a fresh calendar to
    ``path`` or raise. It runs in a worker thread so open-trade monitors keep
    running, and the main loop waits at most ``deadline_seconds`` for it.
    ``notifier(type=..., title=..., message=..., metadata=...)`` is awaited
    once when the calendar starts blocking trading and once when it recovers.
    """

    def __init__(
        self,
        calendar_path: str | Path,
        *,
        settings: CalendarRefreshSettings | None = None,
        fetcher: Fetcher = refresh_calendar,
        clock: Callable[[], datetime] = _utc_now,
        notifier: Notifier | None = None,
        log: Callable[[str], Any] = print,
    ) -> None:
        self.calendar_path = Path(calendar_path)
        self.settings = settings or CalendarRefreshSettings()
        self.notifier = notifier
        self._fetcher = fetcher
        self._clock = clock
        self._log = log
        # Plain guard (never manually halted) so it reports the calendar state.
        self._guard = EconomicNewsGuard(self.calendar_path)
        self.consecutive_failures = 0
        self.next_retry_at: datetime | None = None
        self.last_error: str | None = None
        self.last_success_at: datetime | None = None
        self.blocked_reason: str | None = None
        self._last_banner_at: datetime | None = None
        self._inflight: asyncio.Future[Any] | None = None

    @classmethod
    def from_env(cls, calendar_path: str | Path, **kwargs: Any) -> EconomicCalendarRefreshScheduler:
        return cls(calendar_path, settings=CalendarRefreshSettings.from_env(), **kwargs)

    def describe(self) -> str:
        settings = self.settings
        return (
            f"refresh every {_duration(settings.interval)} and from "
            f"{_duration(settings.lead_time)} before expiry, timeout "
            f"{settings.timeout_seconds:g}s, retry backoff "
            f"{_duration(settings.retry_initial)}-{_duration(settings.retry_max)}"
        )

    def refresh_reason(self, now: datetime | None = None) -> str | None:
        """Why a refresh is due now, or ``None`` when it is not."""

        now = now or self._clock()
        if self.next_retry_at is not None and now < self.next_retry_at:
            return None

        times = read_calendar_times(self.calendar_path)
        if times.valid_until is None:
            return "unavailable"
        if times.valid_until < now:
            return "stale"

        # The file's generated_at covers refreshes made outside this process
        # (update_economic_calendar.py); a future one is not trusted. The
        # in-memory success time keeps an odd file from causing a fetch loop.
        refreshed = [
            moment
            for moment in (times.generated_at, self.last_success_at)
            if moment is not None and moment <= now
        ]
        if not refreshed:
            return "interval"
        age = now - max(refreshed)
        if age >= self.settings.interval:
            return "interval"
        if (
            times.valid_until - now <= self.settings.lead_time
            and age >= self.settings.min_spacing
        ):
            return "lead_time"
        return None

    async def tick(self) -> RefreshAttempt | None:
        """One main-loop step: refresh if due, then report the calendar state.

        Never raises (cancellation aside): a bug here must not stop the runner
        from managing open trades, and the guard stays fail-closed regardless.
        """

        try:
            attempt = await self._maybe_refresh()
            await self._report_state()
            return attempt
        except Exception as exc:
            self._log(
                "!!! Economic calendar refresh scheduler error: "
                f"{type(exc).__name__}: {exc}"
            )
            return None

    def report_block(self, symbol: str, decision: NewsGuardDecision) -> None:
        """Loud log line for a trade refused because the calendar is bad."""

        if decision.reason_code not in CALENDAR_BLOCK_CODES:
            return
        self._log(
            f"!!! [{symbol.upper()}] TRADE BLOCKED - ECONOMIC CALENDAR "
            f"{decision.reason_code} (fail-closed, no order until a fresh "
            f"calendar is in place) | {self._state_summary()}"
        )

    async def _maybe_refresh(self) -> RefreshAttempt | None:
        if self._inflight is not None:
            if not self._inflight.done():
                return None
            late, self._inflight = self._inflight, None
            if (
                not late.cancelled()
                and late.exception() is None
                and self._calendar_decision().reason_code not in CALENDAR_BLOCK_CODES
            ):
                self._mark_success()
                self._log(
                    "Economic calendar refresh that timed out has since "
                    "completed: valid until "
                    f"{_iso(read_calendar_times(self.calendar_path).valid_until)}."
                )

        reason = self.refresh_reason()
        if reason is None:
            return None

        fetch = asyncio.ensure_future(
            asyncio.to_thread(
                self._fetcher,
                self.calendar_path,
                timeout_seconds=self.settings.timeout_seconds,
            )
        )
        deadline = self.settings.deadline_seconds
        try:
            payload = await asyncio.wait_for(asyncio.shield(fetch), timeout=deadline)
        except TimeoutError:
            # The worker thread cannot be killed. Keep it as in flight so a
            # second fetch never races it for the calendar file.
            self._inflight = fetch
            fetch.add_done_callback(_discard_result)
            return self._record_failure(reason, f"TimeoutError: no response within {deadline:g}s")
        except Exception as exc:
            return self._record_failure(reason, f"{type(exc).__name__}: {exc}")

        decision = self._calendar_decision()
        if decision.reason_code in CALENDAR_BLOCK_CODES:
            return self._record_failure(
                reason, f"refresh left no valid calendar ({decision.reason_code})"
            )

        self._mark_success()
        events = payload.get("events") if isinstance(payload, dict) else None
        self._log(
            f"Economic calendar refreshed ({reason}): "
            f"{len(events) if isinstance(events, list) else 'unknown'} events, "
            f"valid until {_iso(read_calendar_times(self.calendar_path).valid_until)}."
        )
        return RefreshAttempt(reason=reason, succeeded=True)

    def _mark_success(self) -> None:
        self.consecutive_failures = 0
        self.next_retry_at = None
        self.last_error = None
        self.last_success_at = self._clock()

    def _record_failure(self, reason: str, error: str) -> RefreshAttempt:
        now = self._clock()
        self.consecutive_failures += 1
        self.last_error = error[:300]
        backoff = self.settings.retry_initial * (2 ** min(self.consecutive_failures - 1, 20))
        self.next_retry_at = now + min(self.settings.retry_max, backoff)

        valid_until = read_calendar_times(self.calendar_path).valid_until
        if valid_until is not None and valid_until >= now:
            state = f"current calendar still valid until {_iso(valid_until)}"
        else:
            state = "CALENDAR STALE OR MISSING - TRADING BLOCKED"
        self._log(
            f"!!! Economic calendar refresh FAILED ({reason}) | {self.last_error} | "
            f"failure #{self.consecutive_failures}, next retry at "
            f"{_iso(self.next_retry_at)} | {state}"
        )
        return RefreshAttempt(reason=reason, succeeded=False, error=self.last_error)

    def _calendar_decision(self) -> NewsGuardDecision:
        return self._guard.evaluate(symbol=_PROBE_SYMBOL, now=self._clock())

    async def _report_state(self) -> None:
        now = self._clock()
        reason_code = self._calendar_decision().reason_code

        if reason_code in CALENDAR_BLOCK_CODES:
            newly_blocked = self.blocked_reason is None
            self.blocked_reason = reason_code
            if (
                newly_blocked
                or self._last_banner_at is None
                or now - self._last_banner_at >= self.settings.block_reminder
            ):
                self._last_banner_at = now
                self._log_block_banner(reason_code)
            if newly_blocked:
                times = read_calendar_times(self.calendar_path)
                await self._notify(
                    type="AI_PAUSED",
                    title="AI trading blocked: economic calendar out of date",
                    message=(
                        "The economic news calendar is no longer valid "
                        f"({reason_code}, valid until {_iso(times.valid_until)}). "
                        "Every new trade stays blocked until a fresh calendar "
                        "is downloaded; the runner keeps retrying."
                    ),
                    metadata={
                        "reason_code": reason_code,
                        "valid_until": _iso(times.valid_until),
                        "consecutive_failures": self.consecutive_failures,
                        "last_error": self.last_error,
                    },
                )
            return

        if self.blocked_reason is not None:
            previous = self.blocked_reason
            self.blocked_reason = None
            self._last_banner_at = None
            valid_until = _iso(read_calendar_times(self.calendar_path).valid_until)
            self._log(
                f"Economic calendar restored (was {previous}): valid until "
                f"{valid_until}. News-guarded trading is unblocked."
            )
            await self._notify(
                type="AI_RESUMED",
                title="AI trading unblocked: economic calendar refreshed",
                message=(
                    f"A fresh economic news calendar is in place (valid until "
                    f"{valid_until}). Trades are no longer blocked by it."
                ),
                metadata={"previous_reason_code": previous, "valid_until": valid_until},
            )

    def _log_block_banner(self, reason_code: str) -> None:
        bar = "!" * 46
        for line in (
            bar,
            " ECONOMIC CALENDAR BLOCK - EVERY NEW TRADE REFUSED",
            f" Reason        : {reason_code} (fail-closed by design)",
            f" Refresh state : {self._state_summary()}",
            bar,
        ):
            self._log(line)

    def _state_summary(self) -> str:
        times = read_calendar_times(self.calendar_path)
        if self._inflight is not None and not self._inflight.done():
            next_try = "previous fetch still in flight"
        elif self.next_retry_at is not None:
            next_try = f"next retry at {_iso(self.next_retry_at)}"
        else:
            next_try = "retrying on the next loop"
        failures = f"failures {self.consecutive_failures}"
        if self.last_error:
            failures += f" (last: {self.last_error})"
        return (
            f"valid until {_iso(times.valid_until)}, generated "
            f"{_iso(times.generated_at)}, {failures}, {next_try}"
        )

    async def _notify(self, **notification: Any) -> None:
        if self.notifier is None:
            return
        try:
            await asyncio.wait_for(
                self.notifier(**notification),
                timeout=self.settings.deadline_seconds,
            )
        except Exception as exc:
            self._log(
                f"Economic calendar notification failed: {type(exc).__name__}: {exc}"
            )


def _discard_result(future: asyncio.Future[Any]) -> None:
    # Marks a timed-out fetch's exception as retrieved (no asyncio warning).
    if not future.cancelled():
        future.exception()
