
"""
Gold Scalp AI V4
BLIND HISTORICAL VALIDATION

Strategy entitlement:
    ULTIMATE ONLY

Validation only:
- No teacher/manual levels.
- Strict closed-candle snapshots.
- Historical tick price.
- HTF fresh demand first.
- M15/M5 refinement.
- Fib + structure precision clusters.
- One entry only per snapshot.
- Future data is revealed ONLY after AI levels are frozen.

Research risk proxy:
    BUY entry
    SL  = entry - $3
    2R  = entry + $6
    3R  = entry + $9

The $3 stop is NOT frozen as the final strategy rule.

READ ONLY.
NO ORDERS.
NO DATABASE.
NO RUNNER.
"""

from datetime import (
    date,
    datetime,
    time,
    timedelta,
    timezone,
)
from pathlib import Path
from zoneinfo import ZoneInfo
import csv

import MetaTrader5 as mt5

from scripts import gold_scalp_snapshot_v321 as strict
from scripts import gold_scalp_ltf_refinement_v34 as v34


SYMBOL = "XAUUSD"

STRATEGY_ID = "gold_scalp_video_strategy"
REQUIRED_PLAN = "ULTIMATE"

JORDAN = ZoneInfo(
    "Asia/Amman"
)

# ----------------------------------------------------------
# INITIAL BLIND SAMPLE
#
# 6 business days x 3 snapshots/day ~= 18 snapshots.
#
# If this works correctly, V4.1 will expand this sample
# substantially.
# ----------------------------------------------------------

START_DATE = date(
    2026,
    8,
    3,
)

END_DATE = date(
    2026,
    8,
    10,
)

SNAPSHOT_TIMES = [
    time(10, 0),
    time(13, 0),
    time(16, 0),
]

# Candidate levels must be below the snapshot market.
MIN_ENTRY_DISTANCE = 0.50
MAX_ENTRY_DISTANCE = 25.00

LEVELS_PER_SNAPSHOT = 3

# Research outcome window.
OUTCOME_HOURS = 4

RESEARCH_STOP_DISTANCE = 3.00
TARGET_2R_DISTANCE = 6.00
TARGET_3R_DISTANCE = 9.00

CSV_PATH = Path(
    "gold_scalp_v4_validation.csv"
)


def business_dates(
    start,
    end,
):
    current = start

    while current <= end:

        if current.weekday() < 5:
            yield current

        current += timedelta(
            days=1
        )


def snapshot_datetimes():
    for day in business_dates(
        START_DATE,
        END_DATE,
    ):

        for snapshot_time in (
            SNAPSHOT_TIMES
        ):

            local = datetime.combine(
                day,
                snapshot_time,
                tzinfo=JORDAN,
            )

            yield (
                local,
                local.astimezone(
                    timezone.utc
                ),
            )


def generate_ai_levels(
    snapshot_utc,
    snapshot_price,
):
    """
    Generate AI precision levels WITHOUT any
    teacher/manual price input.
    """

    (
        snapshot_zones,
        _
    ) = strict.discover_snapshot(
        snapshot_utc,
        snapshot_price,
    )

    parents = v34.get_parent_zones(
        snapshot_zones,
        snapshot_price,
    )

    if not parents:
        return [], 0, 0

    (
        micro_zones,
        candles_map,
        _
    ) = v34.build_micro_zones(
        snapshot_utc,
        snapshot_price,
        parents,
    )

    if not micro_zones:
        return (
            [],
            len(parents),
            0,
        )

    raw_levels = (
        v34.build_raw_levels(
            micro_zones,
            candles_map,
            parents,
        )
    )

    if not raw_levels:
        return (
            [],
            len(parents),
            len(micro_zones),
        )

    tolerance = (
        v34.adaptive_tolerance(
            candles_map
        )
    )

    clusters = (
        v34.cluster_levels(
            raw_levels,
            tolerance,
            snapshot_price,
        )
    )

    # ------------------------------------------------------
    # IMPORTANT:
    # Filter AFTER AI generation.
    #
    # No teacher prices.
    # ------------------------------------------------------

    eligible = []

    for cluster in clusters:

        price = float(
            cluster["price"]
        )

        distance = (
            snapshot_price
            - price
        )

        if (
            distance
            < MIN_ENTRY_DISTANCE
        ):
            continue

        if (
            distance
            > MAX_ENTRY_DISTANCE
        ):
            continue

        eligible.append(
            cluster
        )

    # Existing V3.4 score only.
    # No calibration to teacher example.
    eligible.sort(
        key=lambda x: (
            -x["score"],
            x["distance"],
        )
    )

    return (
        eligible[
            :LEVELS_PER_SNAPSHOT
        ],
        len(parents),
        len(micro_zones),
    )


def future_m1_rates(
    snapshot_utc,
):
    """
    Future data is loaded ONLY after levels
    have already been generated/frozen.
    """

    start = (
        snapshot_utc
        + timedelta(seconds=1)
    )

    end = (
        snapshot_utc
        + timedelta(
            hours=OUTCOME_HOURS
        )
    )

    rates = mt5.copy_rates_range(
        SYMBOL,
        mt5.TIMEFRAME_M1,
        start,
        end,
    )

    if rates is None:
        return []

    return list(
        rates
    )


def find_first_entry(
    levels,
    rates,
):
    """
    ONE ENTRY ONLY.

    For BUY levels approached from above:
    if multiple candidate levels are touched
    during the same M1 candle, select the
    highest price because it would normally
    be encountered first on the descent.

    This is a conservative bar-based
    approximation; tick sequencing is a
    future validation upgrade.
    """

    for bar_index, bar in enumerate(
        rates
    ):

        low = float(
            bar["low"]
        )

        high = float(
            bar["high"]
        )

        touched = [
            level
            for level in levels
            if (
                low
                <= float(
                    level["price"]
                )
                <= high
            )
        ]

        if not touched:
            continue

        chosen = max(
            touched,
            key=lambda x: float(
                x["price"]
            ),
        )

        return (
            bar_index,
            chosen,
        )

    return (
        None,
        None,
    )


def outcome_before_stop(
    rates,
    start_index,
    entry,
    target,
    stop,
):
    """
    Determine whether TARGET or STOP occurs first.

    If both occur inside the same M1 candle,
    count STOP first (conservative).
    """

    for bar in rates[
        start_index:
    ]:

        low = float(
            bar["low"]
        )

        high = float(
            bar["high"]
        )

        stop_hit = (
            low <= stop
        )

        target_hit = (
            high >= target
        )

        if (
            stop_hit
            and target_hit
        ):
            return (
                False,
                "SAME_BAR_STOP_FIRST",
            )

        if stop_hit:
            return (
                False,
                "STOP",
            )

        if target_hit:
            return (
                True,
                "TARGET",
            )

    return (
        False,
        "TIMEOUT",
    )


def mae_mfe(
    rates,
    start_index,
    entry,
):
    max_adverse = 0.0
    max_favorable = 0.0

    for bar in rates[
        start_index:
    ]:

        low = float(
            bar["low"]
        )

        high = float(
            bar["high"]
        )

        adverse = max(
            0.0,
            entry - low,
        )

        favorable = max(
            0.0,
            high - entry,
        )

        max_adverse = max(
            max_adverse,
            adverse,
        )

        max_favorable = max(
            max_favorable,
            favorable,
        )

    return (
        max_adverse,
        max_favorable,
    )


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


def main():

    print()
    print("=" * 96)
    print(
        " GOLD SCALP AI V4 - BLIND HISTORICAL VALIDATION"
    )
    print("=" * 96)

    print()
    print(
        f"Strategy      : "
        f"{STRATEGY_ID}"
    )

    print(
        f"Required plan : "
        f"{REQUIRED_PLAN} ONLY"
    )

    print(
        f"Period        : "
        f"{START_DATE} -> {END_DATE}"
    )

    print(
        "Snapshots/day : "
        + ", ".join(
            t.strftime("%H:%M")
            for t
            in SNAPSHOT_TIMES
        )
        + " Jordan"
    )

    print()
    print(
        "Research SL   : "
        f"${RESEARCH_STOP_DISTANCE:.2f}"
    )

    print(
        "Research 2R   : "
        f"+${TARGET_2R_DISTANCE:.2f}"
    )

    print(
        "Research 3R   : "
        f"+${TARGET_3R_DISTANCE:.2f}"
    )

    print(
        f"Future window : "
        f"{OUTCOME_HOURS} hours"
    )

    print()

    if not mt5.initialize():

        raise RuntimeError(
            f"MT5 init failed: "
            f"{mt5.last_error()}"
        )

    rows = []

    try:

        if not mt5.symbol_select(
            SYMBOL,
            True,
        ):

            raise RuntimeError(
                "Could not select XAUUSD."
            )

        snapshot_number = 0

        for (
            local_time,
            snapshot_utc,
        ) in snapshot_datetimes():

            snapshot_number += 1

            print(
                "-" * 96
            )

            print(
                f"Snapshot #{snapshot_number:02d} "
                f"{local_time:%Y-%m-%d %H:%M} Jordan"
            )

            try:

                quote = (
                    strict.historical_tick(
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
                ) = generate_ai_levels(
                    snapshot_utc,
                    snapshot_price,
                )

            except Exception as exc:

                print(
                    f"SKIP ERROR: "
                    f"{exc}"
                )

                rows.append(
                    {
                        "snapshot_jordan": (
                            local_time.isoformat()
                        ),
                        "snapshot_price": "",
                        "parents": "",
                        "micro_zones": "",
                        "candidate_levels": "",
                        "entry": "",
                        "entry_time_utc": "",
                        "status": "ERROR",
                        "result_2r": "",
                        "result_3r": "",
                        "mae": "",
                        "mfe": "",
                        "error": str(exc),
                    }
                )

                continue

            level_prices = [
                float(
                    level["price"]
                )
                for level in levels
            ]

            print(
                f"Price       : "
                f"{snapshot_price:.2f}"
            )

            print(
                f"HTF parents : "
                f"{parent_count}"
            )

            print(
                f"LTF zones   : "
                f"{micro_count}"
            )

            if not levels:

                print(
                    "AI levels   : NONE"
                )

                rows.append(
                    {
                        "snapshot_jordan": (
                            local_time.isoformat()
                        ),
                        "snapshot_price": (
                            f"{snapshot_price:.2f}"
                        ),
                        "parents": (
                            parent_count
                        ),
                        "micro_zones": (
                            micro_count
                        ),
                        "candidate_levels": "",
                        "entry": "",
                        "entry_time_utc": "",
                        "status": "NO_SETUP",
                        "result_2r": "",
                        "result_3r": "",
                        "mae": "",
                        "mfe": "",
                        "error": "",
                    }
                )

                continue

            print(
                "AI levels   : "
                + ", ".join(
                    f"{price:.2f}"
                    for price
                    in level_prices
                )
            )

            # --------------------------------------------------
            # LEVELS ARE NOW FROZEN.
            #
            # Only now is future price data requested.
            # --------------------------------------------------

            rates = future_m1_rates(
                snapshot_utc
            )

            if not rates:

                print(
                    "Future M1   : NO DATA"
                )

                continue

            (
                entry_index,
                chosen,
            ) = find_first_entry(
                levels,
                rates,
            )

            if chosen is None:

                print(
                    "Result      : "
                    "NOT TOUCHED"
                )

                rows.append(
                    {
                        "snapshot_jordan": (
                            local_time.isoformat()
                        ),
                        "snapshot_price": (
                            f"{snapshot_price:.2f}"
                        ),
                        "parents": (
                            parent_count
                        ),
                        "micro_zones": (
                            micro_count
                        ),
                        "candidate_levels": (
                            "|".join(
                                f"{p:.2f}"
                                for p
                                in level_prices
                            )
                        ),
                        "entry": "",
                        "entry_time_utc": "",
                        "status": "NOT_TOUCHED",
                        "result_2r": "",
                        "result_3r": "",
                        "mae": "",
                        "mfe": "",
                        "error": "",
                    }
                )

                continue

            entry = float(
                chosen["price"]
            )

            stop = (
                entry
                - RESEARCH_STOP_DISTANCE
            )

            target_2r = (
                entry
                + TARGET_2R_DISTANCE
            )

            target_3r = (
                entry
                + TARGET_3R_DISTANCE
            )

            entry_bar = rates[
                entry_index
            ]

            entry_time = (
                datetime.fromtimestamp(
                    int(
                        entry_bar["time"]
                    ),
                    tz=timezone.utc,
                )
            )

            (
                win_2r,
                reason_2r,
            ) = outcome_before_stop(
                rates,
                entry_index,
                entry,
                target_2r,
                stop,
            )

            (
                win_3r,
                reason_3r,
            ) = outcome_before_stop(
                rates,
                entry_index,
                entry,
                target_3r,
                stop,
            )

            (
                mae,
                mfe,
            ) = mae_mfe(
                rates,
                entry_index,
                entry,
            )

            print(
                f"ENTRY       : "
                f"{entry:.2f}"
            )

            print(
                f"Entry UTC   : "
                f"{entry_time:%Y-%m-%d %H:%M}"
            )

            print(
                f"2R          : "
                + (
                    "WIN"
                    if win_2r
                    else "FAIL"
                )
                + f" ({reason_2r})"
            )

            print(
                f"3R          : "
                + (
                    "WIN"
                    if win_3r
                    else "FAIL"
                )
                + f" ({reason_3r})"
            )

            print(
                f"MAE         : "
                f"${mae:.2f}"
            )

            print(
                f"MFE         : "
                f"${mfe:.2f}"
            )

            rows.append(
                {
                    "snapshot_jordan": (
                        local_time.isoformat()
                    ),
                    "snapshot_price": (
                        f"{snapshot_price:.2f}"
                    ),
                    "parents": (
                        parent_count
                    ),
                    "micro_zones": (
                        micro_count
                    ),
                    "candidate_levels": (
                        "|".join(
                            f"{p:.2f}"
                            for p
                            in level_prices
                        )
                    ),
                    "entry": (
                        f"{entry:.2f}"
                    ),
                    "entry_time_utc": (
                        entry_time.isoformat()
                    ),
                    "status": "TRADE",
                    "result_2r": (
                        "WIN"
                        if win_2r
                        else f"FAIL:{reason_2r}"
                    ),
                    "result_3r": (
                        "WIN"
                        if win_3r
                        else f"FAIL:{reason_3r}"
                    ),
                    "mae": (
                        f"{mae:.2f}"
                    ),
                    "mfe": (
                        f"{mfe:.2f}"
                    ),
                    "error": "",
                }
            )

        # ==================================================
        # SUMMARY
        # ==================================================

        total = len(
            rows
        )

        setups = sum(
            1
            for row in rows
            if row["candidate_levels"]
        )

        trades = [
            row
            for row in rows
            if row["status"]
            == "TRADE"
        ]

        trade_count = len(
            trades
        )

        untouched = sum(
            1
            for row in rows
            if row["status"]
            == "NOT_TOUCHED"
        )

        no_setup = sum(
            1
            for row in rows
            if row["status"]
            == "NO_SETUP"
        )

        wins_2r = sum(
            1
            for row in trades
            if row["result_2r"]
            == "WIN"
        )

        wins_3r = sum(
            1
            for row in trades
            if row["result_3r"]
            == "WIN"
        )

        avg_mae = (
            sum(
                float(
                    row["mae"]
                )
                for row in trades
            )
            / trade_count
            if trade_count
            else 0.0
        )

        avg_mfe = (
            sum(
                float(
                    row["mfe"]
                )
                for row in trades
            )
            / trade_count
            if trade_count
            else 0.0
        )

        print()
        print("=" * 96)
        print(
            " V4 BLIND VALIDATION SUMMARY"
        )
        print("=" * 96)

        print(
            f"Snapshots tested : "
            f"{total}"
        )

        print(
            f"AI setups        : "
            f"{setups}"
        )

        print(
            f"No setup         : "
            f"{no_setup}"
        )

        print(
            f"Not touched      : "
            f"{untouched}"
        )

        print(
            f"Trades triggered : "
            f"{trade_count}"
        )

        print()
        print(
            f"2R wins          : "
            f"{wins_2r}/{trade_count}"
        )

        print(
            f"2R hit rate      : "
            f"{percent(wins_2r, trade_count):.2f}%"
        )

        print()
        print(
            f"3R wins          : "
            f"{wins_3r}/{trade_count}"
        )

        print(
            f"3R hit rate      : "
            f"{percent(wins_3r, trade_count):.2f}%"
        )

        print()
        print(
            f"Average MAE      : "
            f"${avg_mae:.2f}"
        )

        print(
            f"Average MFE      : "
            f"${avg_mfe:.2f}"
        )

        # Save detailed evidence.
        fieldnames = [
            "snapshot_jordan",
            "snapshot_price",
            "parents",
            "micro_zones",
            "candidate_levels",
            "entry",
            "entry_time_utc",
            "status",
            "result_2r",
            "result_3r",
            "mae",
            "mfe",
            "error",
        ]

        with CSV_PATH.open(
            "w",
            newline="",
            encoding="utf-8",
        ) as handle:

            writer = csv.DictWriter(
                handle,
                fieldnames=fieldnames,
            )

            writer.writeheader()

            writer.writerows(
                rows
            )

        print()
        print(
            f"CSV evidence     : "
            f"{CSV_PATH.resolve()}"
        )

        print()
        print("=" * 96)
        print(
            " V4 AUDIT / SAFETY"
        )
        print("=" * 96)

        print(
            "Strategy entitlement = "
            "ULTIMATE ONLY."
        )

        print(
            "Teacher levels were NOT "
            "used anywhere in V4."
        )

        print(
            "AI levels were frozen BEFORE "
            "future M1 data was loaded."
        )

        print(
            "ONE ENTRY ONLY per snapshot."
        )

        print(
            "$3 stop is RESEARCH ONLY, "
            "not a frozen strategy rule."
        )

        print(
            "Same-bar SL + TP is counted "
            "as STOP first."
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
        print("=" * 96)
        print(
            " GOLD SCALP AI V4 = COMPLETE"
        )
        print("=" * 96)

    finally:

        mt5.shutdown()


if __name__ == "__main__":
    main()
