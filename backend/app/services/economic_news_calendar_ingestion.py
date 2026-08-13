from __future__ import annotations

import hashlib
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

from app.services.economic_news_guard import EconomicNewsGuard

DEFAULT_CALENDAR_URL = (
    "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
)


def normalize_provider_events(raw_events: Any, *, fetched_at: datetime) -> dict[str, Any]:
    if not isinstance(raw_events, list):
        raise ValueError("Economic-calendar provider response must be a list.")

    events: list[dict[str, str]] = []
    latest = fetched_at
    for raw in raw_events:
        if not isinstance(raw, dict):
            continue

        impact = str(raw.get("impact", "")).strip().upper()
        if impact not in {"HIGH", "MEDIUM"}:
            continue

        currency = str(raw.get("country", "")).strip().upper()
        title = str(raw.get("title", "")).strip()
        raw_date = str(raw.get("date", "")).strip()
        if len(currency) != 3 or not currency.isalpha() or not title or not raw_date:
            continue

        starts_at = datetime.fromisoformat(raw_date.replace("Z", "+00:00"))
        if starts_at.tzinfo is None:
            raise ValueError("Provider event timestamp must include a timezone.")
        starts_at = starts_at.astimezone(UTC)
        latest = max(latest, starts_at)
        identity = f"{starts_at.isoformat()}|{currency}|{title}"
        event_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]
        events.append(
            {
                "id": event_id,
                "title": title,
                "currency": currency,
                "impact": impact,
                "starts_at": starts_at.isoformat().replace("+00:00", "Z"),
            }
        )

    if not events:
        raise ValueError("Provider returned no HIGH or MEDIUM economic events.")

    # The weekly feed must be refreshed at every runner start. Its final event
    # plus twelve hours defines the maximum trusted lifetime.
    valid_until = latest + timedelta(hours=12)
    return {
        "generated_at": fetched_at.isoformat().replace("+00:00", "Z"),
        "valid_until": valid_until.isoformat().replace("+00:00", "Z"),
        "source": "Forex Factory weekly public calendar feed",
        "events": sorted(events, key=lambda item: item["starts_at"]),
    }


def refresh_calendar(
    destination: str | Path,
    *,
    source_url: str | None = None,
    timeout_seconds: float = 20.0,
) -> dict[str, Any]:
    url = source_url or os.getenv("FOREXAI_NEWS_CALENDAR_URL", "").strip()
    url = url or DEFAULT_CALENDAR_URL
    request = Request(url, headers={"User-Agent": "ForexAI-DemoRunner/1.0"})
    with urlopen(request, timeout=timeout_seconds) as response:  # noqa: S310
        raw_events = json.loads(response.read().decode("utf-8"))

    now = datetime.now(UTC)
    payload = normalize_provider_events(raw_events, fetched_at=now)
    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    temporary.replace(path)
    return payload


def refresh_or_use_valid_calendar(
    destination: str | Path,
    *,
    source_url: str | None = None,
    timeout_seconds: float = 20.0,
) -> tuple[dict[str, Any], bool, str | None]:
    """Refresh the feed, falling back only to a still-valid local calendar."""

    path = Path(destination)
    try:
        payload = refresh_calendar(
            path,
            source_url=source_url,
            timeout_seconds=timeout_seconds,
        )
        return payload, True, None
    except Exception as exc:
        decision = EconomicNewsGuard(path).evaluate(symbol="EURUSD")
        if decision.reason_code in {
            "NEWS_CALENDAR_UNAVAILABLE",
            "NEWS_CALENDAR_STALE",
        }:
            raise RuntimeError(
                "Economic calendar refresh failed and no valid local fallback exists."
            ) from exc

        payload = json.loads(path.read_text(encoding="utf-8"))
        warning = f"{type(exc).__name__}: provider refresh failed"
        return payload, False, warning
