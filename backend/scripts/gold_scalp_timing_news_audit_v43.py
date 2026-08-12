
"""
Gold Scalp AI V4.3
NEWS + SESSION TIMING AUDIT

Strategy:
    gold_scalp_video_strategy

Plan:
    ULTIMATE ONLY

IMPORTANT:
    Gold SL remains:
        30 gold pips
        = 3.00 XAUUSD price movement

This script DOES NOT regenerate or optimize AI zones.

It audits the exact V4.1 historical trades against:
- verified scheduled high-impact US events
- news blackout windows
- event-between-snapshot-and-entry reset rule
- first 30 minutes of Tokyo/London/New York session

Research only.
NO ORDERS.
NO DATABASE.
NO RUNNER.
NO LIVE MONEY.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
import csv


CSV_PATH = Path(
    "gold_scalp_v41_validation.csv"
)

NEW_YORK = ZoneInfo(
    "America/New_York"
)

UTC = ZoneInfo(
    "UTC"
)


# ==========================================================
# NEWS CALENDAR
#
# All times below are America/New_York local time.
#
# This is a HISTORICAL AUDIT calendar only.
# Later live system will use a dynamic economic calendar.
# ==========================================================

@dataclass(frozen=True)
class NewsEvent:
    name: str
    tier: str
    local_time: datetime

    @property
    def utc_time(self):
        return (
            self.local_time
            .replace(
                tzinfo=NEW_YORK
            )
            .astimezone(
                UTC
            )
        )


def event(
    year,
    month,
    day,
    hour,
    minute,
    name,
    tier,
):
    return NewsEvent(
        name=name,
        tier=tier,
        local_time=datetime(
            year,
            month,
            day,
            hour,
            minute,
        ),
    )


NEWS_EVENTS = [

    # ------------------------------------------------------
    # JULY 2026
    # ------------------------------------------------------

    event(
        2026, 7, 2, 8, 30,
        "Employment Situation / NFP",
        "A",
    ),

    event(
        2026, 7, 2, 8, 30,
        "Jobless Claims",
        "B",
    ),

    event(
        2026, 7, 8, 14, 0,
        "FOMC Minutes",
        "A",
    ),

    event(
        2026, 7, 9, 8, 30,
        "Jobless Claims",
        "B",
    ),

    event(
        2026, 7, 14, 8, 30,
        "CPI",
        "A",
    ),

    event(
        2026, 7, 15, 8, 30,
        "PPI",
        "B",
    ),

    event(
        2026, 7, 16, 8, 30,
        "Retail Sales",
        "B",
    ),

    event(
        2026, 7, 16, 8, 30,
        "Jobless Claims",
        "B",
    ),

    event(
        2026, 7, 23, 8, 30,
        "Jobless Claims",
        "B",
    ),

    event(
        2026, 7, 27, 8, 30,
        "Durable Goods",
        "B",
    ),

    event(
        2026, 7, 29, 14, 0,
        "FOMC Rate Decision",
        "A",
    ),

    event(
        2026, 7, 30, 8, 30,
        "GDP Advance",
        "A",
    ),

    event(
        2026, 7, 30, 8, 30,
        "Personal Income / PCE",
        "A",
    ),

    event(
        2026, 7, 30, 8, 30,
        "Jobless Claims",
        "B",
    ),

    event(
        2026, 7, 31, 8, 30,
        "Employment Cost Index",
        "B",
    ),

    # ------------------------------------------------------
    # AUGUST 2026
    # ------------------------------------------------------

    event(
        2026, 8, 4, 10, 0,
        "JOLTS",
        "B",
    ),

    event(
        2026, 8, 6, 8, 30,
        "Productivity and Costs",
        "B",
    ),

    event(
        2026, 8, 6, 8, 30,
        "Jobless Claims",
        "B",
    ),

    event(
        2026, 8, 7, 8, 30,
        "Employment Situation / NFP",
        "A",
    ),
]


# ==========================================================
# SESSION RESEARCH CONVENTION
#
# We are NOT declaring these as final live rules yet.
#
# Tokyo:
#     09:00 Asia/Tokyo
#
# London:
#     08:00 Europe/London
#
# New York:
#     08:00 America/New_York
#
# DST is handled by ZoneInfo.
# ==========================================================

SESSIONS = [
    (
        "TOKYO",
        ZoneInfo(
            "Asia/Tokyo"
        ),
        9,
        0,
    ),
    (
        "LONDON",
        ZoneInfo(
            "Europe/London"
        ),
        8,
        0,
    ),
    (
        "NEW_YORK",
        ZoneInfo(
            "America/New_York"
        ),
        8,
        0,
    ),
]

SESSION_OPEN_BLOCK_MINUTES = 30


# ==========================================================
# TWO NEWS PROFILES
#
# STANDARD:
# Tier A = -60 / +60
# Tier B = -30 / +60
#
# CONSERVATIVE:
# Tier A = -90 / +90
# Tier B = -30 / +60
#
# We compare them.
# We do NOT optimize after seeing result.
# ==========================================================

PROFILES = {
    "STANDARD": {
        "A_BEFORE": 60,
        "A_AFTER": 60,
        "B_BEFORE": 30,
        "B_AFTER": 60,
    },
    "CONSERVATIVE": {
        "A_BEFORE": 90,
        "A_AFTER": 90,
        "B_BEFORE": 30,
        "B_AFTER": 60,
    },
}


def parse_datetime(
    value,
):
    dt = datetime.fromisoformat(
        value
    )

    if dt.tzinfo is None:
        raise ValueError(
            f"Timezone missing: {value}"
        )

    return dt.astimezone(
        UTC
    )


def news_window(
    news_event,
    profile,
):
    if news_event.tier == "A":

        before = profile[
            "A_BEFORE"
        ]

        after = profile[
            "A_AFTER"
        ]

    else:

        before = profile[
            "B_BEFORE"
        ]

        after = profile[
            "B_AFTER"
        ]

    event_time = (
        news_event.utc_time
    )

    start = (
        event_time
        - timedelta(
            minutes=before
        )
    )

    end = (
        event_time
        + timedelta(
            minutes=after
        )
    )

    return (
        start,
        end,
    )


def audit_news(
    snapshot_utc,
    entry_utc,
    profile,
):
    reasons = []

    for news_event in NEWS_EVENTS:

        event_utc = (
            news_event.utc_time
        )

        (
            window_start,
            window_end,
        ) = news_window(
            news_event,
            profile,
        )

        # ------------------------------------------
        # Snapshot itself occurred in news blackout.
        #
        # We do not trust a fresh setup created
        # during the news disturbance.
        # ------------------------------------------

        if (
            window_start
            <= snapshot_utc
            <= window_end
        ):

            reasons.append(
                (
                    "SNAPSHOT_NEAR_NEWS: "
                    f"{news_event.name} "
                    f"(Tier {news_event.tier})"
                )
            )

        # ------------------------------------------
        # Entry is directly inside blackout.
        # ------------------------------------------

        if (
            window_start
            <= entry_utc
            <= window_end
        ):

            reasons.append(
                (
                    "ENTRY_NEAR_NEWS: "
                    f"{news_event.name} "
                    f"(Tier {news_event.tier})"
                )
            )

        # ------------------------------------------
        # Critical reset rule:
        #
        # Setup was created BEFORE important news,
        # then entry happened AFTER that news.
        #
        # Old analysis must be discarded and the
        # market re-analysed after the event.
        # ------------------------------------------

        if (
            snapshot_utc
            < event_utc
            < entry_utc
        ):

            reasons.append(
                (
                    "NEWS_BETWEEN_SETUP_AND_ENTRY: "
                    f"{news_event.name} "
                    f"(Tier {news_event.tier})"
                )
            )

    return list(
        dict.fromkeys(
            reasons
        )
    )


def audit_session_open(
    entry_utc,
):
    reasons = []

    for (
        session_name,
        session_zone,
        open_hour,
        open_minute,
    ) in SESSIONS:

        local = entry_utc.astimezone(
            session_zone
        )

        if local.weekday() >= 5:
            continue

        session_open = (
            local.replace(
                hour=open_hour,
                minute=open_minute,
                second=0,
                microsecond=0,
            )
        )

        session_guard_end = (
            session_open
            + timedelta(
                minutes=(
                    SESSION_OPEN_BLOCK_MINUTES
                )
            )
        )

        if (
            session_open
            <= local
            < session_guard_end
        ):

            reasons.append(
                (
                    f"SESSION_OPEN: "
                    f"{session_name} "
                    f"{session_open:%H:%M}"
                )
            )

    return reasons


def evaluate_row(
    row,
    profile,
):
    snapshot_utc = (
        parse_datetime(
            row[
                "snapshot_jordan"
            ]
        )
    )

    entry_utc = (
        parse_datetime(
            row[
                "entry_utc"
            ]
        )
    )

    news_reasons = audit_news(
        snapshot_utc,
        entry_utc,
        profile,
    )

    session_reasons = (
        audit_session_open(
            entry_utc
        )
    )

    reasons = (
        news_reasons
        + session_reasons
    )

    return {
        "blocked": bool(
            reasons
        ),
        "reasons": reasons,
        "snapshot_utc": (
            snapshot_utc
        ),
        "entry_utc": (
            entry_utc
        ),
    }


def percent(
    numerator,
    denominator,
):
    if denominator == 0:
        return 0.0

    return (
        numerator
        / denominator
        * 100.0
    )


def result_summary(
    trades,
    profile,
):
    kept = []
    blocked = []

    for row in trades:

        audit = evaluate_row(
            row,
            profile,
        )

        if audit["blocked"]:
            blocked.append(
                (
                    row,
                    audit,
                )
            )

        else:
            kept.append(
                row
            )

    wins_2r = sum(
        1
        for row in kept
        if row[
            "result_2r"
        ] == "WIN"
    )

    wins_3r = sum(
        1
        for row in kept
        if row[
            "result_3r"
        ] == "WIN"
    )

    blocked_wins = sum(
        1
        for row, _
        in blocked
        if row[
            "result_3r"
        ] == "WIN"
    )

    blocked_losses = (
        len(blocked)
        - blocked_wins
    )

    return {
        "kept": kept,
        "blocked": blocked,
        "wins_2r": wins_2r,
        "wins_3r": wins_3r,
        "blocked_wins": (
            blocked_wins
        ),
        "blocked_losses": (
            blocked_losses
        ),
    }


def main():

    if not CSV_PATH.exists():

        raise SystemExit(
            "ERROR: "
            "gold_scalp_v41_validation.csv "
            "not found."
        )

    with CSV_PATH.open(
        "r",
        encoding="utf-8",
        newline="",
    ) as handle:

        rows = list(
            csv.DictReader(
                handle
            )
        )

    trades = [
        row
        for row in rows
        if row[
            "status"
        ] == "TRADE"
    ]

    original_2r_wins = sum(
        1
        for row in trades
        if row[
            "result_2r"
        ] == "WIN"
    )

    original_3r_wins = sum(
        1
        for row in trades
        if row[
            "result_3r"
        ] == "WIN"
    )

    print()
    print("=" * 100)
    print(
        " GOLD SCALP AI V4.3 - "
        "NEWS + SESSION TIMING AUDIT"
    )
    print("=" * 100)

    print()
    print(
        "Strategy      : "
        "gold_scalp_video_strategy"
    )

    print(
        "Required plan : "
        "ULTIMATE ONLY"
    )

    print()
    print(
        "SL            : "
        "30 gold pips"
    )

    print(
        "Price move    : "
        "3.00 XAUUSD"
    )

    print(
        "Session guard : "
        f"first "
        f"{SESSION_OPEN_BLOCK_MINUTES} "
        "minutes"
    )

    print()
    print("=" * 100)
    print(
        " ORIGINAL V4.1"
    )
    print("=" * 100)

    print(
        f"Trades         : "
        f"{len(trades)}"
    )

    print(
        f"2R wins        : "
        f"{original_2r_wins}/"
        f"{len(trades)} "
        f"({percent(original_2r_wins, len(trades)):.2f}%)"
    )

    print(
        f"3R wins        : "
        f"{original_3r_wins}/"
        f"{len(trades)} "
        f"({percent(original_3r_wins, len(trades)):.2f}%)"
    )

    for (
        profile_name,
        profile,
    ) in PROFILES.items():

        summary = result_summary(
            trades,
            profile,
        )

        kept = summary[
            "kept"
        ]

        blocked = summary[
            "blocked"
        ]

        print()
        print("=" * 100)

        print(
            f" PROFILE: "
            f"{profile_name}"
        )

        print("=" * 100)

        print(
            "Tier A window : "
            f"-{profile['A_BEFORE']} / "
            f"+{profile['A_AFTER']} min"
        )

        print(
            "Tier B window : "
            f"-{profile['B_BEFORE']} / "
            f"+{profile['B_AFTER']} min"
        )

        print(
            "Session open  : "
            f"first "
            f"{SESSION_OPEN_BLOCK_MINUTES} min"
        )

        print()
        print(
            f"Trades kept       : "
            f"{len(kept)}"
        )

        print(
            f"Trades blocked    : "
            f"{len(blocked)}"
        )

        print(
            f"Blocked losses    : "
            f"{summary['blocked_losses']}"
        )

        print(
            f"Blocked winners   : "
            f"{summary['blocked_wins']}"
        )

        print()

        print(
            f"2R wins kept      : "
            f"{summary['wins_2r']}/"
            f"{len(kept)}"
        )

        print(
            f"2R kept hit rate  : "
            f"{percent(summary['wins_2r'], len(kept)):.2f}%"
        )

        print()

        print(
            f"3R wins kept      : "
            f"{summary['wins_3r']}/"
            f"{len(kept)}"
        )

        print(
            f"3R kept hit rate  : "
            f"{percent(summary['wins_3r'], len(kept)):.2f}%"
        )

        print()
        print(
            "BLOCKED TRADE AUDIT"
        )
        print("-" * 100)

        if not blocked:

            print(
                "NONE"
            )

        for (
            row,
            audit,
        ) in blocked:

            print()

            print(
                "Snapshot : "
                f"{row['snapshot_jordan']}"
            )

            print(
                "Entry    : "
                f"{row['entry_utc']}"
            )

            print(
                "Entry px : "
                f"{row['entry']}"
            )

            print(
                "3R       : "
                f"{row['result_3r']}"
            )

            for reason in (
                audit["reasons"]
            ):

                print(
                    f"BLOCK    : "
                    f"{reason}"
                )

    print()
    print("=" * 100)
    print(
        " V4.3 INTERPRETATION RULE"
    )
    print("=" * 100)

    print(
        "This is DIAGNOSIS on the same "
        "10 historical trades."
    )

    print(
        "A better filtered hit rate is "
        "NOT proof of strategy quality."
    )

    print(
        "We will NOT tune the rules to "
        "these 10 trades."
    )

    print(
        "If timing/news filtering looks useful, "
        "next step is a new blind validation."
    )

    print()
    print(
        "Important news occurring between "
        "setup creation and entry forces "
        "fresh re-analysis."
    )

    print(
        "Session-open filter blocks NEW ENTRY "
        "only."
    )

    print(
        "SL remains 30 gold pips "
        "= 3.00 XAUUSD price movement."
    )

    print()
    print(
        "NO ORDER_CHECK"
    )

    print(
        "NO ORDER_SEND"
    )

    print(
        "NO DATABASE WRITE"
    )

    print(
        "NO RUNNER"
    )

    print(
        "NO LIVE MONEY"
    )

    print()
    print("=" * 100)
    print(
        " GOLD SCALP AI V4.3 = COMPLETE"
    )
    print("=" * 100)


if __name__ == "__main__":
    main()
