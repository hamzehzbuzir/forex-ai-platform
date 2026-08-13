from __future__ import annotations

import os
from pathlib import Path

from app.services.economic_news_calendar_ingestion import refresh_or_use_valid_calendar


def main() -> None:
    backend_root = Path(__file__).resolve().parents[1]
    destination = Path(
        os.getenv("FOREXAI_NEWS_CALENDAR_PATH", "").strip()
        or backend_root / "data" / "news" / "economic_calendar.json"
    )
    payload, refreshed, warning = refresh_or_use_valid_calendar(destination)
    state = "refreshed" if refreshed else "valid local fallback"
    print(
        f"Economic calendar {state}: "
        f"{len(payload['events'])} events; valid until {payload['valid_until']}."
    )
    if warning:
        print(f"Calendar provider warning: {warning}.")


if __name__ == "__main__":
    main()
