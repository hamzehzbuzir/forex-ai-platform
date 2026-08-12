from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

SUPPORTED_IMPACTS = {"HIGH", "MEDIUM"}


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _parse_time(value: Any) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Economic-news timestamps must be non-empty strings.")
    normalized = value.strip().replace("Z", "+00:00")
    return _utc(datetime.fromisoformat(normalized))


def symbol_currencies(symbol: str) -> frozenset[str]:
    normalized = "".join(character for character in symbol.upper() if character.isalpha())
    if len(normalized) < 6:
        return frozenset()
    return frozenset({normalized[:3], normalized[3:6]})


@dataclass(frozen=True)
class EconomicNewsEvent:
    event_id: str
    title: str
    currency: str
    impact: str
    starts_at: datetime


@dataclass(frozen=True)
class NewsGuardDecision:
    allowed: bool
    reason_code: str
    message: str
    event: EconomicNewsEvent | None = None
    blocked_from: datetime | None = None
    blocked_until: datetime | None = None


class EconomicNewsGuard:
    """Fail-closed economic-news gate for broker order execution.

    The calendar is deliberately provider-neutral. A trusted ingestion job must
    atomically refresh a JSON file containing ``generated_at``, ``valid_until``
    and ``events``. Missing, malformed, or stale input blocks trading.
    """

    def __init__(
        self,
        calendar_path: str | Path,
        *,
        high_before_minutes: int = 45,
        high_after_minutes: int = 30,
        medium_before_minutes: int = 20,
        medium_after_minutes: int = 15,
        block_medium_impact: bool = False,
        manual_halt: bool = False,
    ) -> None:
        self.calendar_path = Path(calendar_path)
        self.high_before = timedelta(minutes=max(0, high_before_minutes))
        self.high_after = timedelta(minutes=max(0, high_after_minutes))
        self.medium_before = timedelta(minutes=max(0, medium_before_minutes))
        self.medium_after = timedelta(minutes=max(0, medium_after_minutes))
        self.block_medium_impact = block_medium_impact
        self.manual_halt = manual_halt

    @classmethod
    def from_env(cls) -> EconomicNewsGuard:
        backend_root = Path(__file__).resolve().parents[2]
        default_path = backend_root / "data" / "news" / "economic_calendar.json"

        def integer(name: str, default: int) -> int:
            raw = os.getenv(name, "").strip()
            return int(raw) if raw else default

        def boolean(name: str, default: bool = False) -> bool:
            raw = os.getenv(name, "").strip().lower()
            if not raw:
                return default
            return raw in {"1", "true", "yes", "on"}

        return cls(
            os.getenv("FOREXAI_NEWS_CALENDAR_PATH", "").strip() or default_path,
            high_before_minutes=integer("FOREXAI_NEWS_HIGH_BEFORE_MINUTES", 45),
            high_after_minutes=integer("FOREXAI_NEWS_HIGH_AFTER_MINUTES", 30),
            medium_before_minutes=integer("FOREXAI_NEWS_MEDIUM_BEFORE_MINUTES", 20),
            medium_after_minutes=integer("FOREXAI_NEWS_MEDIUM_AFTER_MINUTES", 15),
            block_medium_impact=boolean("FOREXAI_NEWS_BLOCK_MEDIUM", False),
            manual_halt=boolean("FOREXAI_NEWS_MANUAL_HALT", False),
        )

    def evaluate(self, *, symbol: str, now: datetime | None = None) -> NewsGuardDecision:
        evaluated_at = _utc(now or datetime.now(UTC))

        if self.manual_halt:
            return NewsGuardDecision(
                allowed=False,
                reason_code="NEWS_MANUAL_HALT",
                message="Trading is paused by the economic-news manual halt.",
            )

        try:
            payload = json.loads(self.calendar_path.read_text(encoding="utf-8"))
            valid_until = _parse_time(payload.get("valid_until"))
            raw_events = payload.get("events")
            if not isinstance(raw_events, list):
                raise ValueError("events must be a list")
        except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
            return NewsGuardDecision(
                allowed=False,
                reason_code="NEWS_CALENDAR_UNAVAILABLE",
                message=f"Economic calendar unavailable or invalid: {type(exc).__name__}.",
            )

        if valid_until < evaluated_at:
            return NewsGuardDecision(
                allowed=False,
                reason_code="NEWS_CALENDAR_STALE",
                message="Economic calendar is stale; trading remains blocked.",
            )

        currencies = symbol_currencies(symbol)
        if not currencies:
            return NewsGuardDecision(
                allowed=False,
                reason_code="NEWS_SYMBOL_UNSUPPORTED",
                message=f"Cannot determine news currencies for {symbol!r}.",
            )

        try:
            events = [self._event(item) for item in raw_events]
        except (TypeError, ValueError, KeyError) as exc:
            return NewsGuardDecision(
                allowed=False,
                reason_code="NEWS_CALENDAR_UNAVAILABLE",
                message=f"Economic calendar contains an invalid event: {type(exc).__name__}.",
            )

        for event in sorted(events, key=lambda item: item.starts_at):
            if event.currency not in currencies:
                continue
            if event.impact == "MEDIUM" and not self.block_medium_impact:
                continue

            before, after = (
                (self.high_before, self.high_after)
                if event.impact == "HIGH"
                else (self.medium_before, self.medium_after)
            )
            blocked_from = event.starts_at - before
            blocked_until = event.starts_at + after
            if blocked_from <= evaluated_at <= blocked_until:
                return NewsGuardDecision(
                    allowed=False,
                    reason_code=f"NEWS_{event.impact}_IMPACT_WINDOW",
                    message=(
                        f"{event.currency} {event.impact.lower()}-impact event "
                        f"{event.title!r} blocks {symbol.upper()}."
                    ),
                    event=event,
                    blocked_from=blocked_from,
                    blocked_until=blocked_until,
                )

        return NewsGuardDecision(
            allowed=True,
            reason_code="NEWS_CLEAR",
            message=f"No blocking economic-news window for {symbol.upper()}.",
        )

    @staticmethod
    def _event(payload: Any) -> EconomicNewsEvent:
        if not isinstance(payload, dict):
            raise TypeError("event must be an object")
        impact = str(payload["impact"]).strip().upper()
        if impact not in SUPPORTED_IMPACTS:
            raise ValueError("event impact must be HIGH or MEDIUM")
        currency = str(payload["currency"]).strip().upper()
        if len(currency) != 3 or not currency.isalpha():
            raise ValueError("event currency must be a 3-letter code")
        return EconomicNewsEvent(
            event_id=str(payload["id"]).strip(),
            title=str(payload["title"]).strip(),
            currency=currency,
            impact=impact,
            starts_at=_parse_time(payload["starts_at"]),
        )
