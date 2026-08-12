
"""
GOLD SCALP AI V4.4
BLIND NEWS + SESSION HOLDOUT VALIDATION

ULTIMATE ONLY

NEW HOLDOUT PERIOD:
    2026-06-01 -> 2026-06-30

This period was NOT used by V4.1/V4.3.

Gold convention:
    SL  = 30 pips = 3.00 XAUUSD movement
    2R  = 60 pips = 6.00
    3R  = 90 pips = 9.00

No teacher levels.
Historical ticks.
News known before entry.
Session-open guard tested.
No orders.
No runner.
"""

from dataclasses import dataclass
from datetime import (
    date,
    datetime,
    timedelta,
    timezone,
)
from zoneinfo import ZoneInfo

import MetaTrader5 as mt5

from scripts import gold_scalp_blind_validation_v41 as v41


# ==========================================================
# HOLDOUT PERIOD
# ==========================================================

v41.START_DATE = date(
    2026,
    6,
    1,
)

v41.END_DATE = date(
    2026,
    6,
    30,
)


# ==========================================================
# TIME ZONES
# ==========================================================

NY = ZoneInfo(
    "America/New_York"
)

UTC = timezone.utc


# ==========================================================
# HISTORICAL NEWS CALENDAR
# ==========================================================

@dataclass(frozen=True)
class NewsEvent:
    name: str
    tier: str
    utc_time: datetime


def news(
    year,
    month,
    day,
    hour,
    minute,
    name,
    tier,
):
    local = datetime(
        year,
        month,
        day,
        hour,
        minute,
        tzinfo=NY,
    )

    return NewsEvent(
        name=name,
        tier=tier,
        utc_time=local.astimezone(
            UTC
        ),
    )


NEWS = [

    # JOLTS
    news(
        2026, 6, 2,
        10, 0,
        "JOLTS",
        "B",
    ),

    # Productivity + Claims
    news(
        2026, 6, 4,
        8, 30,
        "Productivity and Costs",
        "B",
    ),

    news(
        2026, 6, 4,
        8, 30,
        "Jobless Claims",
        "B",
    ),

    # NFP
    news(
        2026, 6, 5,
        8, 30,
        "Employment Situation / NFP",
        "A",
    ),

    # CPI
    news(
        2026, 6, 10,
        8, 30,
        "CPI",
        "A",
    ),

    # PPI + Claims
    news(
        2026, 6, 11,
        8, 30,
        "PPI",
        "B",
    ),

    news(
        2026, 6, 11,
        8, 30,
        "Jobless Claims",
        "B",
    ),

    # Retail Sales
    news(
        2026, 6, 17,
        8, 30,
        "Retail Sales",
        "B",
    ),

    # FOMC
    news(
        2026, 6, 17,
        14, 0,
        "FOMC Rate Decision",
        "A",
    ),

    # Claims
    news(
        2026, 6, 18,
        8, 30,
        "Jobless Claims",
        "B",
    ),

    # GDP + PCE + Durable + Claims
    news(
        2026, 6, 25,
        8, 30,
        "GDP",
        "A",
    ),

    news(
        2026, 6, 25,
        8, 30,
        "Personal Income / PCE",
        "A",
    ),

    news(
        2026, 6, 25,
        8, 30,
        "Durable Goods",
        "B",
    ),

    news(
        2026, 6, 25,
        8, 30,
        "Jobless Claims",
        "B",
    ),

    # JOLTS
    news(
        2026, 6, 30,
        10, 0,
        "JOLTS",
        "B",
    ),
]


# ==========================================================
# PRE-REGISTERED PROFILES
#
# We compare BOTH.
# We do not change them after seeing June results.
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


# ==========================================================
# SESSION OPEN RESEARCH GUARD
# ==========================================================

SESSION_BLOCK_MINUTES = 30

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


def news_bounds(
    event,
    profile,
):

    if event.tier == "A":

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

    return (
        event.utc_time
        - timedelta(
            minutes=before
        ),
        event.utc_time
        + timedelta(
            minutes=after
        ),
    )


def snapshot_news_block(
    snapshot_utc,
    profile,
):

    reasons = []

    for event in NEWS:

        start, end = news_bounds(
            event,
            profile,
        )

        if (
            start
            <= snapshot_utc
            <= end
        ):

            reasons.append(
                f"{event.name} "
                f"Tier {event.tier}"
            )

    return reasons


def news_reset_before_entry(
    snapshot_utc,
    current_utc,
    profile,
):
    """
    Setup existed before blackout starts.

    Once blackout begins, old setup is
    invalidated before any new entry.
    """

    for event in NEWS:

        start, _ = news_bounds(
            event,
            profile,
        )

        if (
            snapshot_utc
            < start
            <= current_utc
        ):

            return (
                "NEWS_RESET: "
                f"{event.name} "
                f"Tier {event.tier}"
            )

    return None


def session_open_reason(
    utc_time,
):

    for (
        name,
        zone,
        hour,
        minute,
    ) in SESSIONS:

        local = utc_time.astimezone(
            zone
        )

        if local.weekday() >= 5:
            continue

        session_open = local.replace(
            hour=hour,
            minute=minute,
            second=0,
            microsecond=0,
        )

        session_end = (
            session_open
            + timedelta(
                minutes=(
                    SESSION_BLOCK_MINUTES
                )
            )
        )

        if (
            session_open
            <= local
            < session_end
        ):

            return (
                f"SESSION_OPEN_{name}"
            )

    return None


def find_entry_with_guards(
    levels,
    ticks,
    snapshot_utc,
    profile,
):
    """
    BUY limit research simulation.

    Important behavior:

    1. If news blackout starts BEFORE entry,
       old setup is cancelled.

    2. If first fresh touch occurs during
       session-open guard, we skip the setup.

       This is intentionally conservative:
       the first touch consumed freshness.
    """

    level_prices = [
        float(
            level["price"]
        )
        for level in levels
    ]

    for index, tick in enumerate(
        ticks
    ):

        current_utc = (
            v41.tick_time(
                tick
            )
        )

        reset = news_reset_before_entry(
            snapshot_utc,
            current_utc,
            profile,
        )

        if reset:

            return (
                None,
                None,
                "NEWS_RESET",
                reset,
            )

        ask = float(
            tick["ask"]
        )

        if ask <= 0:
            continue

        touched = [
            price
            for price
            in level_prices
            if ask <= price
        ]

        if not touched:
            continue

        entry = max(
            touched
        )

        session_reason = (
            session_open_reason(
                current_utc
            )
        )

        if session_reason:

            return (
                None,
                None,
                "SESSION_BLOCK",
                session_reason,
            )

        return (
            index,
            entry,
            "TRADE",
            "",
        )

    return (
        None,
        None,
        "NOT_TOUCHED",
        "",
    )


def pct(
    a,
    b,
):
    if not b:
        return 0.0

    return (
        a
        / b
        * 100.0
    )


def run_profile(
    profile_name,
    profile,
):

    seen = {}

    counters = {
        "snapshots": 0,
        "snapshot_news": 0,
        "no_setup": 0,
        "setups": 0,
        "duplicate": 0,
        "news_reset": 0,
        "session_block": 0,
        "not_touched": 0,
        "trades": 0,
        "wins_2r": 0,
        "wins_3r": 0,
    }

    blocked_reasons = []

    print()
    print("=" * 100)

    print(
        f" PROFILE {profile_name}"
    )

    print("=" * 100)

    for (
        local_time,
        snapshot_utc,
    ) in v41.snapshots():

        counters[
            "snapshots"
        ] += 1

        # --------------------------------------------------
        # NEWS FILTER BEFORE SETUP GENERATION
        # --------------------------------------------------

        snapshot_reasons = (
            snapshot_news_block(
                snapshot_utc,
                profile,
            )
        )

        if snapshot_reasons:

            counters[
                "snapshot_news"
            ] += 1

            blocked_reasons.append(
                (
                    local_time,
                    "SNAPSHOT_NEWS",
                    "; ".join(
                        snapshot_reasons
                    ),
                )
            )

            continue

        try:

            quote = (
                v41.strict.historical_tick(
                    snapshot_utc
                )
            )

            snapshot_price = float(
                quote["mid"]
            )

            (
                levels,
                parent_count,
                micro_count,
                fingerprint,
            ) = v41.generate_levels(
                snapshot_utc,
                snapshot_price,
            )

        except Exception as exc:

            print(
                f"ERROR "
                f"{local_time}: "
                f"{exc}"
            )

            continue

        if not levels:

            counters[
                "no_setup"
            ] += 1

            continue

        counters[
            "setups"
        ] += 1

        # --------------------------------------------------
        # SAME V4.1 DEDUP
        # --------------------------------------------------

        if v41.is_duplicate(
            fingerprint,
            snapshot_utc,
            seen,
        ):

            counters[
                "duplicate"
            ] += 1

            continue

        if fingerprint:

            seen[
                fingerprint
            ] = snapshot_utc

        # --------------------------------------------------
        # LEVELS ARE FROZEN.
        #
        # ONLY NOW LOAD FUTURE TICKS.
        # --------------------------------------------------

        ticks = (
            v41.historical_ticks_after(
                snapshot_utc
            )
        )

        if not ticks:
            continue

        (
            entry_index,
            entry,
            status,
            reason,
        ) = find_entry_with_guards(
            levels,
            ticks,
            snapshot_utc,
            profile,
        )

        if status == "NEWS_RESET":

            counters[
                "news_reset"
            ] += 1

            blocked_reasons.append(
                (
                    local_time,
                    status,
                    reason,
                )
            )

            continue

        if status == "SESSION_BLOCK":

            counters[
                "session_block"
            ] += 1

            blocked_reasons.append(
                (
                    local_time,
                    status,
                    reason,
                )
            )

            continue

        if status == "NOT_TOUCHED":

            counters[
                "not_touched"
            ] += 1

            continue

        counters[
            "trades"
        ] += 1

        result_2r = (
            v41.evaluate_long_ticks(
                ticks,
                entry_index,
                entry,
                v41.TP_2R_PRICE_DISTANCE,
            )
        )

        result_3r = (
            v41.evaluate_long_ticks(
                ticks,
                entry_index,
                entry,
                v41.TP_3R_PRICE_DISTANCE,
            )
        )

        if (
            result_2r["result"]
            == "WIN"
        ):

            counters[
                "wins_2r"
            ] += 1

        if (
            result_3r["result"]
            == "WIN"
        ):

            counters[
                "wins_3r"
            ] += 1

        entry_time = (
            v41.tick_time(
                ticks[
                    entry_index
                ]
            )
        )

        print()
        print("-" * 100)

        print(
            f"{local_time:%Y-%m-%d %H:%M} Jordan"
        )

        print(
            f"Snapshot : "
            f"{snapshot_price:.2f}"
        )

        print(
            "Levels   : "
            + ", ".join(
                f"{float(x['price']):.2f}"
                for x in levels
            )
        )

        print(
            f"ENTRY    : "
            f"{entry:.2f}"
        )

        print(
            f"UTC      : "
            f"{entry_time:%Y-%m-%d %H:%M:%S}"
        )

        print(
            f"2R       : "
            f"{result_2r['result']}"
        )

        print(
            f"3R       : "
            f"{result_3r['result']}"
        )

        print(
            f"MAE 3R   : "
            f"{result_3r['mae']:.2f}"
        )

        print(
            f"MFE 3R   : "
            f"{result_3r['mfe']:.2f}"
        )

    print()
    print("=" * 100)

    print(
        f" V4.4 {profile_name} SUMMARY"
    )

    print("=" * 100)

    print(
        f"Snapshots tested      : "
        f"{counters['snapshots']}"
    )

    print(
        f"Snapshot news blocked : "
        f"{counters['snapshot_news']}"
    )

    print(
        f"AI setups generated   : "
        f"{counters['setups']}"
    )

    print(
        f"No setup              : "
        f"{counters['no_setup']}"
    )

    print(
        f"Duplicate skipped     : "
        f"{counters['duplicate']}"
    )

    print(
        f"News reset pre-entry  : "
        f"{counters['news_reset']}"
    )

    print(
        f"Session first-touch   : "
        f"{counters['session_block']}"
    )

    print(
        f"Not touched           : "
        f"{counters['not_touched']}"
    )

    print(
        f"Trades triggered      : "
        f"{counters['trades']}"
    )

    print()

    print(
        f"2R wins               : "
        f"{counters['wins_2r']}/"
        f"{counters['trades']}"
    )

    print(
        f"2R hit rate           : "
        f"{pct(counters['wins_2r'], counters['trades']):.2f}%"
    )

    print()

    print(
        f"3R wins               : "
        f"{counters['wins_3r']}/"
        f"{counters['trades']}"
    )

    print(
        f"3R hit rate           : "
        f"{pct(counters['wins_3r'], counters['trades']):.2f}%"
    )

    print()
    print(
        "BLOCK / RESET AUDIT"
    )

    print("-" * 100)

    if not blocked_reasons:

        print(
            "NONE"
        )

    for (
        local_time,
        kind,
        reason,
    ) in blocked_reasons:

        print(
            f"{local_time:%Y-%m-%d %H:%M} "
            f"| {kind} "
            f"| {reason}"
        )

    return counters


def main():

    print()
    print("=" * 100)
    print(
        " GOLD SCALP AI V4.4 - "
        "BLIND JUNE HOLDOUT"
    )
    print("=" * 100)

    print()
    print(
        "Strategy      : "
        "gold_scalp_video_strategy"
    )

    print(
        "Plan          : "
        "ULTIMATE ONLY"
    )

    print(
        "Holdout       : "
        "2026-06-01 -> 2026-06-30"
    )

    print()

    print(
        "SL            : "
        "30 gold pips"
    )

    print(
        "SL movement   : "
        "3.00 XAUUSD"
    )

    print(
        "TP 1:2        : "
        "60 gold pips / 6.00"
    )

    print(
        "TP 1:3        : "
        "90 gold pips / 9.00"
    )

    print()
    print(
        "Session guard : "
        "first 30 minutes"
    )

    if not mt5.initialize():

        raise RuntimeError(
            f"MT5 init failed: "
            f"{mt5.last_error()}"
        )

    try:

        if not mt5.symbol_select(
            v41.SYMBOL,
            True,
        ):

            raise RuntimeError(
                "Cannot select XAUUSD."
            )

        results = {}

        for (
            name,
            profile,
        ) in PROFILES.items():

            results[
                name
            ] = run_profile(
                name,
                profile,
            )

        print()
        print("=" * 100)
        print(
            " V4.4 HOLDOUT COMPARISON"
        )
        print("=" * 100)

        for name in (
            "STANDARD",
            "CONSERVATIVE",
        ):

            r = results[
                name
            ]

            print()
            print(
                f"{name}"
            )

            print(
                f"Trades : "
                f"{r['trades']}"
            )

            print(
                f"2R     : "
                f"{r['wins_2r']}/"
                f"{r['trades']} "
                f"= "
                f"{pct(r['wins_2r'], r['trades']):.2f}%"
            )

            print(
                f"3R     : "
                f"{r['wins_3r']}/"
                f"{r['trades']} "
                f"= "
                f"{pct(r['wins_3r'], r['trades']):.2f}%"
            )

            print(
                f"News snapshot block : "
                f"{r['snapshot_news']}"
            )

            print(
                f"News reset          : "
                f"{r['news_reset']}"
            )

            print(
                f"Session blocked     : "
                f"{r['session_block']}"
            )

        print()
        print("=" * 100)
        print(
            " V4.4 SAFETY / AUDIT"
        )
        print("=" * 100)

        print(
            "June 2026 is a new blind holdout."
        )

        print(
            "Teacher levels were NOT used."
        )

        print(
            "News calendar exists BEFORE "
            "setup/entry decision."
        )

        print(
            "Setup is cancelled when a "
            "news blackout starts before entry."
        )

        print(
            "First zone touch during session-open "
            "guard is skipped conservatively."
        )

        print(
            "SL remains 30 gold pips "
            "= 3.00 XAUUSD movement."
        )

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
            " GOLD SCALP AI V4.4 = COMPLETE"
        )
        print("=" * 100)

    finally:

        mt5.shutdown()


if __name__ == "__main__":
    main()
