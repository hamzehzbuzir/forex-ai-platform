
"""
Gold Scalp AI V4.1
LARGE BLIND HISTORICAL TICK VALIDATION

Strategy:
    gold_scalp_video_strategy

Entitlement:
    ULTIMATE ONLY

IMPORTANT XAUUSD convention for this strategy:

    30 pips = 3.00 price movement
    60 pips = 6.00 price movement
    90 pips = 9.00 price movement

This does NOT mean $3 account loss.

Validation:
- strict historical snapshots
- no teacher/manual levels
- AI levels frozen before future ticks
- historical tick sequencing
- ASK triggers BUY entry
- BID evaluates long SL/TP
- one entry per setup
- duplicate setup suppression
- MAE/MFE only until simulated exit

READ ONLY.
NO ORDER_CHECK.
NO ORDER_SEND.
NO DATABASE WRITE.
NO RUNNER.
NO LIVE MONEY.
"""

from datetime import (
    date,
    datetime,
    time,
    timedelta,
    timezone,
)
from pathlib import Path
from statistics import mean, median
import csv

import MetaTrader5 as mt5

from scripts import gold_scalp_snapshot_v321 as strict
from scripts import gold_scalp_ltf_refinement_v34 as v34


SYMBOL = "XAUUSD"

STRATEGY_ID = "gold_scalp_video_strategy"
REQUIRED_PLAN = "ULTIMATE"


# ==========================================================
# LARGE BLIND SAMPLE
# ==========================================================

START_DATE = date(
    2026,
    7,
    1,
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


# ==========================================================
# ENTRY SEARCH
# ==========================================================

MIN_ENTRY_DISTANCE = 0.50
MAX_ENTRY_DISTANCE = 25.00

LEVELS_PER_SETUP = 3

OUTCOME_HOURS = 4


# ==========================================================
# GOLD PIP CONVENTION
# ==========================================================

PIP_PRICE_SIZE = 0.10

SL_PIPS = 30
TP_2R_PIPS = 60
TP_3R_PIPS = 90

SL_PRICE_DISTANCE = (
    SL_PIPS
    * PIP_PRICE_SIZE
)

TP_2R_PRICE_DISTANCE = (
    TP_2R_PIPS
    * PIP_PRICE_SIZE
)

TP_3R_PRICE_DISTANCE = (
    TP_3R_PIPS
    * PIP_PRICE_SIZE
)


# ==========================================================
# DEDUPLICATION
# ==========================================================

# Same underlying top micro-zone sources
# means same setup even if a later snapshot
# sees it again.
DEDUP_HOURS = 12


CSV_PATH = Path(
    "gold_scalp_v41_validation.csv"
)


def business_dates(
    start_date,
    end_date,
):
    current = start_date

    while current <= end_date:

        if current.weekday() < 5:
            yield current

        current += timedelta(
            days=1
        )


def snapshots():

    jordan = strict.JORDAN

    for current_date in business_dates(
        START_DATE,
        END_DATE,
    ):

        for snapshot_time in SNAPSHOT_TIMES:

            local = datetime.combine(
                current_date,
                snapshot_time,
                tzinfo=jordan,
            )

            yield (
                local,
                local.astimezone(
                    timezone.utc
                ),
            )


def generate_levels(
    snapshot_utc,
    snapshot_price,
):
    """
    AI generation only.

    No future data.
    No teacher/manual prices.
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

        return (
            [],
            0,
            0,
            "",
        )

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
            "",
        )

    raw_levels = v34.build_raw_levels(
        micro_zones,
        candles_map,
        parents,
    )

    if not raw_levels:

        return (
            [],
            len(parents),
            len(micro_zones),
            "",
        )

    tolerance = v34.adaptive_tolerance(
        candles_map
    )

    clusters = v34.cluster_levels(
        raw_levels,
        tolerance,
        snapshot_price,
    )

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

    eligible.sort(
        key=lambda x: (
            -x["score"],
            x["distance"],
        )
    )

    chosen = eligible[
        :LEVELS_PER_SETUP
    ]

    # ------------------------------------------
    # Setup fingerprint
    #
    # Uses AI-generated source IDs.
    # No price from teacher/manual call.
    # ------------------------------------------

    source_ids = []

    if chosen:

        # Use strongest candidate's underlying
        # M15/M5 source zones as fingerprint.
        for item in chosen[0]["items"]:

            source_id = getattr(
                item,
                "source_id",
                "",
            )

            if source_id:
                source_ids.append(
                    source_id
                )

    fingerprint = "|".join(
        sorted(
            set(source_ids)
        )
    )

    return (
        chosen,
        len(parents),
        len(micro_zones),
        fingerprint,
    )


def historical_ticks_after(
    snapshot_utc,
):
    """
    Future data requested only AFTER
    AI levels have been generated/frozen.
    """

    start = (
        snapshot_utc
        + timedelta(
            milliseconds=1
        )
    )

    end = (
        snapshot_utc
        + timedelta(
            hours=OUTCOME_HOURS
        )
    )

    ticks = mt5.copy_ticks_range(
        SYMBOL,
        start,
        end,
        mt5.COPY_TICKS_ALL,
    )

    if ticks is None:
        return []

    return list(
        ticks
    )


def tick_time(
    tick,
):
    if "time_msc" in tick.dtype.names:

        return datetime.fromtimestamp(
            int(
                tick["time_msc"]
            ) / 1000.0,
            tz=timezone.utc,
        )

    return datetime.fromtimestamp(
        int(
            tick["time"]
        ),
        tz=timezone.utc,
    )


def find_first_buy_entry(
    levels,
    ticks,
):
    """
    BUY limit simulation.

    ASK must reach the AI level.

    If a tick gaps below multiple levels,
    highest eligible level is treated as
    first encountered.
    """

    prices = [
        float(
            level["price"]
        )
        for level in levels
    ]

    for index, tick in enumerate(
        ticks
    ):

        ask = float(
            tick["ask"]
        )

        if ask <= 0:
            continue

        touched = [
            price
            for price in prices
            if ask <= price
        ]

        if not touched:
            continue

        entry = max(
            touched
        )

        return (
            index,
            entry,
        )

    return (
        None,
        None,
    )


def evaluate_long_ticks(
    ticks,
    start_index,
    entry,
    target_distance,
):
    """
    Long-position evaluation.

    Entry:
        simulated BUY limit price.

    Exit:
        BID, because long position closes
        against the bid side.

    Tick sequencing removes same-M1-bar
    ambiguity.
    """

    stop = (
        entry
        - SL_PRICE_DISTANCE
    )

    target = (
        entry
        + target_distance
    )

    max_adverse = 0.0
    max_favorable = 0.0

    for index in range(
        start_index,
        len(ticks),
    ):

        tick = ticks[index]

        bid = float(
            tick["bid"]
        )

        if bid <= 0:
            continue

        adverse = max(
            0.0,
            entry - bid,
        )

        favorable = max(
            0.0,
            bid - entry,
        )

        max_adverse = max(
            max_adverse,
            adverse,
        )

        max_favorable = max(
            max_favorable,
            favorable,
        )

        if bid <= stop:

            return {
                "result": "FAIL:STOP",
                "exit_index": index,
                "mae": max_adverse,
                "mfe": max_favorable,
            }

        if bid >= target:

            return {
                "result": "WIN",
                "exit_index": index,
                "mae": max_adverse,
                "mfe": max_favorable,
            }

    return {
        "result": "FAIL:TIMEOUT",
        "exit_index": None,
        "mae": max_adverse,
        "mfe": max_favorable,
    }


def is_duplicate(
    fingerprint,
    snapshot_utc,
    seen,
):
    if not fingerprint:
        return False

    previous_time = seen.get(
        fingerprint
    )

    if previous_time is None:
        return False

    difference = (
        snapshot_utc
        - previous_time
    )

    return (
        difference
        <= timedelta(
            hours=DEDUP_HOURS
        )
    )


def percentage(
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


def safe_average(
    values,
):
    if not values:
        return 0.0

    return mean(
        values
    )


def safe_median(
    values,
):
    if not values:
        return 0.0

    return median(
        values
    )


def main():

    print()
    print("=" * 100)
    print(
        " GOLD SCALP AI V4.1 - LARGE BLIND TICK VALIDATION"
    )
    print("=" * 100)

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
        f"{START_DATE}"
        f" -> "
        f"{END_DATE}"
    )

    print(
        "Snapshots/day : "
        + ", ".join(
            t.strftime(
                "%H:%M"
            )
            for t in SNAPSHOT_TIMES
        )
        + " Jordan"
    )

    print()
    print(
        "Gold SL       : "
        f"{SL_PIPS} pips "
        f"= {SL_PRICE_DISTANCE:.2f} "
        "price movement"
    )

    print(
        "TP 1:2       : "
        f"{TP_2R_PIPS} pips "
        f"= {TP_2R_PRICE_DISTANCE:.2f}"
    )

    print(
        "TP 1:3       : "
        f"{TP_3R_PIPS} pips "
        f"= {TP_3R_PRICE_DISTANCE:.2f}"
    )

    print()
    print(
        "IMPORTANT: 30 pips does NOT "
        "mean $3 account loss."
    )

    if not mt5.initialize():

        raise RuntimeError(
            f"MT5 init failed: "
            f"{mt5.last_error()}"
        )

    rows = []

    seen_fingerprints = {}

    snapshots_tested = 0
    ai_setups = 0
    duplicate_setups = 0
    no_setup = 0
    not_touched = 0
    no_tick_data = 0

    try:

        if not mt5.symbol_select(
            SYMBOL,
            True,
        ):

            raise RuntimeError(
                "Cannot select XAUUSD."
            )

        for (
            local_time,
            snapshot_utc,
        ) in snapshots():

            snapshots_tested += 1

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
                    fingerprint,
                ) = generate_levels(
                    snapshot_utc,
                    snapshot_price,
                )

            except Exception as exc:

                rows.append(
                    {
                        "snapshot_jordan": (
                            local_time.isoformat()
                        ),
                        "snapshot_price": "",
                        "parents": "",
                        "micro_zones": "",
                        "levels": "",
                        "fingerprint": "",
                        "status": "ERROR",
                        "entry": "",
                        "entry_utc": "",
                        "result_2r": "",
                        "result_3r": "",
                        "mae_2r": "",
                        "mfe_2r": "",
                        "mae_3r": "",
                        "mfe_3r": "",
                        "error": str(exc),
                    }
                )

                continue

            if not levels:

                no_setup += 1

                rows.append(
                    {
                        "snapshot_jordan": (
                            local_time.isoformat()
                        ),
                        "snapshot_price": (
                            f"{snapshot_price:.2f}"
                        ),
                        "parents": parent_count,
                        "micro_zones": (
                            micro_count
                        ),
                        "levels": "",
                        "fingerprint": "",
                        "status": "NO_SETUP",
                        "entry": "",
                        "entry_utc": "",
                        "result_2r": "",
                        "result_3r": "",
                        "mae_2r": "",
                        "mfe_2r": "",
                        "mae_3r": "",
                        "mfe_3r": "",
                        "error": "",
                    }
                )

                continue

            ai_setups += 1

            if is_duplicate(
                fingerprint,
                snapshot_utc,
                seen_fingerprints,
            ):

                duplicate_setups += 1

                print(
                    f"{local_time:%Y-%m-%d %H:%M} "
                    "DUPLICATE SETUP -> SKIP"
                )

                rows.append(
                    {
                        "snapshot_jordan": (
                            local_time.isoformat()
                        ),
                        "snapshot_price": (
                            f"{snapshot_price:.2f}"
                        ),
                        "parents": parent_count,
                        "micro_zones": (
                            micro_count
                        ),
                        "levels": "|".join(
                            f"{float(x['price']):.2f}"
                            for x in levels
                        ),
                        "fingerprint": (
                            fingerprint
                        ),
                        "status": "DUPLICATE",
                        "entry": "",
                        "entry_utc": "",
                        "result_2r": "",
                        "result_3r": "",
                        "mae_2r": "",
                        "mfe_2r": "",
                        "mae_3r": "",
                        "mfe_3r": "",
                        "error": "",
                    }
                )

                continue

            if fingerprint:

                seen_fingerprints[
                    fingerprint
                ] = snapshot_utc

            # ==================================================
            # AI LEVELS ARE FROZEN HERE.
            #
            # Future ticks are loaded only after this point.
            # ==================================================

            ticks = historical_ticks_after(
                snapshot_utc
            )

            if not ticks:

                no_tick_data += 1

                continue

            (
                entry_index,
                entry,
            ) = find_first_buy_entry(
                levels,
                ticks,
            )

            if entry is None:

                not_touched += 1

                rows.append(
                    {
                        "snapshot_jordan": (
                            local_time.isoformat()
                        ),
                        "snapshot_price": (
                            f"{snapshot_price:.2f}"
                        ),
                        "parents": parent_count,
                        "micro_zones": (
                            micro_count
                        ),
                        "levels": "|".join(
                            f"{float(x['price']):.2f}"
                            for x in levels
                        ),
                        "fingerprint": (
                            fingerprint
                        ),
                        "status": "NOT_TOUCHED",
                        "entry": "",
                        "entry_utc": "",
                        "result_2r": "",
                        "result_3r": "",
                        "mae_2r": "",
                        "mfe_2r": "",
                        "mae_3r": "",
                        "mfe_3r": "",
                        "error": "",
                    }
                )

                continue

            result_2r = evaluate_long_ticks(
                ticks,
                entry_index,
                entry,
                TP_2R_PRICE_DISTANCE,
            )

            result_3r = evaluate_long_ticks(
                ticks,
                entry_index,
                entry,
                TP_3R_PRICE_DISTANCE,
            )

            entry_time = tick_time(
                ticks[
                    entry_index
                ]
            )

            print()
            print("-" * 100)

            print(
                f"{local_time:%Y-%m-%d %H:%M} Jordan"
            )

            print(
                f"Snapshot     : "
                f"{snapshot_price:.2f}"
            )

            print(
                "AI levels    : "
                + ", ".join(
                    f"{float(x['price']):.2f}"
                    for x in levels
                )
            )

            print(
                f"ENTRY        : "
                f"{entry:.2f}"
            )

            print(
                f"Entry UTC    : "
                f"{entry_time:%Y-%m-%d %H:%M:%S.%f}"
            )

            print(
                f"SL 30 pips   : "
                f"{entry - SL_PRICE_DISTANCE:.2f}"
            )

            print(
                f"TP 60 pips   : "
                f"{entry + TP_2R_PRICE_DISTANCE:.2f}"
            )

            print(
                f"TP 90 pips   : "
                f"{entry + TP_3R_PRICE_DISTANCE:.2f}"
            )

            print(
                f"2R           : "
                f"{result_2r['result']}"
            )

            print(
                f"2R MAE       : "
                f"{result_2r['mae']:.2f}"
            )

            print(
                f"2R MFE       : "
                f"{result_2r['mfe']:.2f}"
            )

            print(
                f"3R           : "
                f"{result_3r['result']}"
            )

            print(
                f"3R MAE       : "
                f"{result_3r['mae']:.2f}"
            )

            print(
                f"3R MFE       : "
                f"{result_3r['mfe']:.2f}"
            )

            rows.append(
                {
                    "snapshot_jordan": (
                        local_time.isoformat()
                    ),
                    "snapshot_price": (
                        f"{snapshot_price:.2f}"
                    ),
                    "parents": parent_count,
                    "micro_zones": (
                        micro_count
                    ),
                    "levels": "|".join(
                        f"{float(x['price']):.2f}"
                        for x in levels
                    ),
                    "fingerprint": (
                        fingerprint
                    ),
                    "status": "TRADE",
                    "entry": (
                        f"{entry:.2f}"
                    ),
                    "entry_utc": (
                        entry_time.isoformat()
                    ),
                    "result_2r": (
                        result_2r["result"]
                    ),
                    "result_3r": (
                        result_3r["result"]
                    ),
                    "mae_2r": (
                        f"{result_2r['mae']:.2f}"
                    ),
                    "mfe_2r": (
                        f"{result_2r['mfe']:.2f}"
                    ),
                    "mae_3r": (
                        f"{result_3r['mae']:.2f}"
                    ),
                    "mfe_3r": (
                        f"{result_3r['mfe']:.2f}"
                    ),
                    "error": "",
                }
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

        mae_2r_values = [
            float(row["mae_2r"])
            for row in trades
        ]

        mfe_2r_values = [
            float(row["mfe_2r"])
            for row in trades
        ]

        mae_3r_values = [
            float(row["mae_3r"])
            for row in trades
        ]

        mfe_3r_values = [
            float(row["mfe_3r"])
            for row in trades
        ]

        print()
        print("=" * 100)
        print(
            " V4.1 LARGE BLIND VALIDATION SUMMARY"
        )
        print("=" * 100)

        print(
            f"Snapshots tested     : "
            f"{snapshots_tested}"
        )

        print(
            f"AI setups generated  : "
            f"{ai_setups}"
        )

        print(
            f"No setup             : "
            f"{no_setup}"
        )

        print(
            f"Duplicate skipped    : "
            f"{duplicate_setups}"
        )

        print(
            f"Not touched          : "
            f"{not_touched}"
        )

        print(
            f"No tick data          : "
            f"{no_tick_data}"
        )

        print(
            f"Trades triggered      : "
            f"{trade_count}"
        )

        print()
        print(
            f"2R / 60-pip wins      : "
            f"{wins_2r}/{trade_count}"
        )

        print(
            f"2R hit rate           : "
            f"{percentage(wins_2r, trade_count):.2f}%"
        )

        print()

        print(
            f"3R / 90-pip wins      : "
            f"{wins_3r}/{trade_count}"
        )

        print(
            f"3R hit rate           : "
            f"{percentage(wins_3r, trade_count):.2f}%"
        )

        print()
        print(
            f"Avg MAE to 2R exit    : "
            f"{safe_average(mae_2r_values):.2f}"
        )

        print(
            f"Median MAE to 2R exit : "
            f"{safe_median(mae_2r_values):.2f}"
        )

        print(
            f"Avg MFE to 2R exit    : "
            f"{safe_average(mfe_2r_values):.2f}"
        )

        print()
        print(
            f"Avg MAE to 3R exit    : "
            f"{safe_average(mae_3r_values):.2f}"
        )

        print(
            f"Median MAE to 3R exit : "
            f"{safe_median(mae_3r_values):.2f}"
        )

        print(
            f"Avg MFE to 3R exit    : "
            f"{safe_average(mfe_3r_values):.2f}"
        )

        fieldnames = [
            "snapshot_jordan",
            "snapshot_price",
            "parents",
            "micro_zones",
            "levels",
            "fingerprint",
            "status",
            "entry",
            "entry_utc",
            "result_2r",
            "result_3r",
            "mae_2r",
            "mfe_2r",
            "mae_3r",
            "mfe_3r",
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
            f"CSV evidence          : "
            f"{CSV_PATH.resolve()}"
        )

        print()
        print("=" * 100)
        print(
            " V4.1 AUDIT / SAFETY"
        )
        print("=" * 100)

        print(
            "Strategy entitlement = ULTIMATE ONLY."
        )

        print(
            "SL = 30 gold pips = "
            "3.00 XAUUSD price movement."
        )

        print(
            "30 pips does NOT mean "
            "$3 account loss."
        )

        print(
            "Teacher/manual levels were "
            "NOT used anywhere in V4.1."
        )

        print(
            "AI levels were frozen BEFORE "
            "future historical ticks were loaded."
        )

        print(
            "BUY entry requires ASK to "
            "reach the candidate level."
        )

        print(
            "Long SL/TP evaluation uses BID."
        )

        print(
            "MAE/MFE stop at simulated exit."
        )

        print(
            "Duplicate underlying setups "
            "are suppressed."
        )

        print(
            "ONE ENTRY ONLY per setup."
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
            " GOLD SCALP AI V4.1 = COMPLETE"
        )
        print("=" * 100)

    finally:

        mt5.shutdown()


if __name__ == "__main__":
    main()
