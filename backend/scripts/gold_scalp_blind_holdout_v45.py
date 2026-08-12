
"""
GOLD SCALP AI V4.5
LARGE BLIND HOLDOUT + STANDARD NEWS GUARD

Strategy:
    gold_scalp_video_strategy

Plan:
    ULTIMATE ONLY

Blind period:
    2026-02-01 -> 2026-05-31

Frozen rules:
    SL  = 30 gold pips = 3.00 XAUUSD movement
    2R  = 60 gold pips = 6.00
    3R  = 90 gold pips = 9.00

News:
    STANDARD
    Tier A = -60 / +60 minutes
    Tier B = -30 / +60 minutes

No teacher levels.
No parameter optimization.
No orders.
No runner.
"""

from datetime import date
from pathlib import Path
import csv

import MetaTrader5 as mt5

from scripts import (
    gold_scalp_blind_validation_v41
    as v41
)

from scripts import (
    gold_scalp_blind_news_holdout_v44
    as v44
)


# ==========================================================
# BLIND HOLDOUT
# ==========================================================

v41.START_DATE = date(
    2026,
    2,
    1,
)

v41.END_DATE = date(
    2026,
    5,
    31,
)


# ==========================================================
# VERIFIED HISTORICAL NEWS
# America/New_York local times
# ==========================================================

N = v44.news

v44.NEWS = [

    # ======================================================
    # FEBRUARY 2026
    # ======================================================

    N(
        2026, 2, 5, 8, 30,
        "Jobless Claims",
        "B",
    ),

    N(
        2026, 2, 5, 10, 0,
        "JOLTS",
        "B",
    ),

    N(
        2026, 2, 10, 8, 30,
        "Employment Cost Index",
        "B",
    ),

    N(
        2026, 2, 10, 8, 30,
        "Retail Sales",
        "B",
    ),

    N(
        2026, 2, 11, 8, 30,
        "Employment Situation / NFP",
        "A",
    ),

    N(
        2026, 2, 12, 8, 30,
        "Jobless Claims",
        "B",
    ),

    N(
        2026, 2, 13, 8, 30,
        "CPI",
        "A",
    ),

    N(
        2026, 2, 18, 8, 30,
        "Durable Goods",
        "B",
    ),

    N(
        2026, 2, 18, 14, 0,
        "FOMC Minutes",
        "A",
    ),

    N(
        2026, 2, 19, 8, 30,
        "Jobless Claims",
        "B",
    ),

    N(
        2026, 2, 20, 8, 30,
        "GDP Advance",
        "A",
    ),

    N(
        2026, 2, 20, 8, 30,
        "Personal Income / PCE",
        "A",
    ),

    N(
        2026, 2, 26, 8, 30,
        "Jobless Claims",
        "B",
    ),

    N(
        2026, 2, 27, 8, 30,
        "PPI",
        "B",
    ),


    # ======================================================
    # MARCH 2026
    # ======================================================

    N(
        2026, 3, 5, 8, 30,
        "Productivity and Costs",
        "B",
    ),

    N(
        2026, 3, 5, 8, 30,
        "Jobless Claims",
        "B",
    ),

    N(
        2026, 3, 6, 8, 30,
        "Employment Situation / NFP",
        "A",
    ),

    N(
        2026, 3, 6, 8, 30,
        "Retail Sales",
        "B",
    ),

    N(
        2026, 3, 11, 8, 30,
        "CPI",
        "A",
    ),

    N(
        2026, 3, 12, 8, 30,
        "Jobless Claims",
        "B",
    ),

    N(
        2026, 3, 13, 8, 30,
        "Durable Goods",
        "B",
    ),

    N(
        2026, 3, 13, 8, 30,
        "GDP Second Estimate",
        "A",
    ),

    N(
        2026, 3, 13, 8, 30,
        "Personal Income / PCE",
        "A",
    ),

    N(
        2026, 3, 13, 10, 0,
        "JOLTS",
        "B",
    ),

    N(
        2026, 3, 18, 8, 30,
        "PPI",
        "B",
    ),

    N(
        2026, 3, 18, 14, 0,
        "FOMC Rate Decision",
        "A",
    ),

    N(
        2026, 3, 19, 8, 30,
        "Jobless Claims",
        "B",
    ),

    N(
        2026, 3, 24, 8, 30,
        "Productivity and Costs",
        "B",
    ),

    N(
        2026, 3, 26, 8, 30,
        "Jobless Claims",
        "B",
    ),

    N(
        2026, 3, 31, 10, 0,
        "JOLTS",
        "B",
    ),


    # ======================================================
    # APRIL 2026
    # ======================================================

    N(
        2026, 4, 1, 8, 30,
        "Retail Sales",
        "B",
    ),

    N(
        2026, 4, 2, 8, 30,
        "Jobless Claims",
        "B",
    ),

    N(
        2026, 4, 3, 8, 30,
        "Employment Situation / NFP",
        "A",
    ),

    N(
        2026, 4, 7, 8, 30,
        "Durable Goods",
        "B",
    ),

    N(
        2026, 4, 8, 14, 0,
        "FOMC Minutes",
        "A",
    ),

    N(
        2026, 4, 9, 8, 30,
        "GDP Third Estimate",
        "A",
    ),

    N(
        2026, 4, 9, 8, 30,
        "Personal Income / PCE",
        "A",
    ),

    N(
        2026, 4, 9, 8, 30,
        "Jobless Claims",
        "B",
    ),

    N(
        2026, 4, 10, 8, 30,
        "CPI",
        "A",
    ),

    N(
        2026, 4, 14, 8, 30,
        "PPI",
        "B",
    ),

    N(
        2026, 4, 16, 8, 30,
        "Jobless Claims",
        "B",
    ),

    N(
        2026, 4, 21, 8, 30,
        "Retail Sales",
        "B",
    ),

    N(
        2026, 4, 23, 8, 30,
        "Jobless Claims",
        "B",
    ),

    N(
        2026, 4, 29, 8, 30,
        "Durable Goods",
        "B",
    ),

    N(
        2026, 4, 29, 14, 0,
        "FOMC Rate Decision",
        "A",
    ),

    N(
        2026, 4, 30, 8, 30,
        "GDP Advance",
        "A",
    ),

    N(
        2026, 4, 30, 8, 30,
        "Personal Income / PCE",
        "A",
    ),

    N(
        2026, 4, 30, 8, 30,
        "Employment Cost Index",
        "B",
    ),

    N(
        2026, 4, 30, 8, 30,
        "Jobless Claims",
        "B",
    ),


    # ======================================================
    # MAY 2026
    # ======================================================

    N(
        2026, 5, 5, 10, 0,
        "JOLTS",
        "B",
    ),

    N(
        2026, 5, 7, 8, 30,
        "Productivity and Costs",
        "B",
    ),

    N(
        2026, 5, 7, 8, 30,
        "Jobless Claims",
        "B",
    ),

    N(
        2026, 5, 8, 8, 30,
        "Employment Situation / NFP",
        "A",
    ),

    N(
        2026, 5, 12, 8, 30,
        "CPI",
        "A",
    ),

    N(
        2026, 5, 13, 8, 30,
        "PPI",
        "B",
    ),

    N(
        2026, 5, 14, 8, 30,
        "Retail Sales",
        "B",
    ),

    N(
        2026, 5, 14, 8, 30,
        "Jobless Claims",
        "B",
    ),

    N(
        2026, 5, 20, 14, 0,
        "FOMC Minutes",
        "A",
    ),

    N(
        2026, 5, 21, 8, 30,
        "Jobless Claims",
        "B",
    ),

    N(
        2026, 5, 28, 8, 30,
        "GDP Second Estimate",
        "A",
    ),

    N(
        2026, 5, 28, 8, 30,
        "Personal Income / PCE",
        "A",
    ),

    N(
        2026, 5, 28, 8, 30,
        "Durable Goods",
        "B",
    ),

    N(
        2026, 5, 28, 8, 30,
        "Jobless Claims",
        "B",
    ),
]


PROFILE = (
    v44.PROFILES[
        "STANDARD"
    ]
)

CSV_PATH = Path(
    "gold_scalp_v45_validation.csv"
)


def pct(
    a,
    b,
):
    if not b:
        return 0.0

    return (
        a / b * 100.0
    )


def max_streak(
    results,
    wanted_win,
):
    best = 0
    current = 0

    for result in results:

        is_win = (
            result == "WIN"
        )

        match = (
            is_win
            if wanted_win
            else not is_win
        )

        if match:
            current += 1
            best = max(
                best,
                current,
            )
        else:
            current = 0

    return best


def main():

    print()
    print("=" * 100)
    print(
        " GOLD SCALP AI V4.5 - "
        "LARGE BLIND HOLDOUT"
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
        "2026-02-01 -> 2026-05-31"
    )

    print(
        "News profile  : "
        "STANDARD"
    )

    print()
    print(
        "Tier A        : "
        "-60 / +60 min"
    )

    print(
        "Tier B        : "
        "-30 / +60 min"
    )

    print()
    print(
        "SL            : "
        "30 Gold Pips"
    )

    print(
        "SL movement   : "
        "3.00 XAUUSD"
    )

    print(
        "TP 1:2        : "
        "60 Gold Pips"
    )

    print(
        "TP 1:3        : "
        "90 Gold Pips"
    )

    print()
    print(
        f"News events   : "
        f"{len(v44.NEWS)}"
    )

    if not mt5.initialize():

        raise RuntimeError(
            f"MT5 init failed: "
            f"{mt5.last_error()}"
        )

    rows = []

    seen = {}

    counters = {
        "snapshots": 0,
        "snapshot_news": 0,
        "errors": 0,
        "no_setup": 0,
        "setups": 0,
        "duplicates": 0,
        "news_reset": 0,
        "session_block": 0,
        "not_touched": 0,
        "no_tick_data": 0,
        "trades": 0,
        "wins_2r": 0,
        "wins_3r": 0,
        "stops_2r": 0,
        "stops_3r": 0,
        "timeouts_2r": 0,
        "timeouts_3r": 0,
    }

    try:

        if not mt5.symbol_select(
            v41.SYMBOL,
            True,
        ):

            raise RuntimeError(
                "Cannot select XAUUSD."
            )

        for (
            local_time,
            snapshot_utc,
        ) in v41.snapshots():

            counters[
                "snapshots"
            ] += 1

            # ==============================================
            # NEWS CHECK BEFORE SETUP
            # ==============================================

            news_reasons = (
                v44.snapshot_news_block(
                    snapshot_utc,
                    PROFILE,
                )
            )

            if news_reasons:

                counters[
                    "snapshot_news"
                ] += 1

                continue

            # ==============================================
            # STRICT AI GENERATION
            # ==============================================

            try:

                quote = (
                    v41.strict
                    .historical_tick(
                        snapshot_utc
                    )
                )

                snapshot_price = float(
                    quote["mid"]
                )

                (
                    levels,
                    parents,
                    micro_zones,
                    fingerprint,
                ) = v41.generate_levels(
                    snapshot_utc,
                    snapshot_price,
                )

            except Exception as exc:

                counters[
                    "errors"
                ] += 1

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

            # ==============================================
            # DEDUP
            # ==============================================

            if v41.is_duplicate(
                fingerprint,
                snapshot_utc,
                seen,
            ):

                counters[
                    "duplicates"
                ] += 1

                continue

            if fingerprint:

                seen[
                    fingerprint
                ] = snapshot_utc

            # ==============================================
            # LEVELS NOW FROZEN
            #
            # FUTURE DATA ONLY AFTER THIS POINT
            # ==============================================

            ticks = (
                v41.historical_ticks_after(
                    snapshot_utc
                )
            )

            if not ticks:

                counters[
                    "no_tick_data"
                ] += 1

                continue

            (
                entry_index,
                entry,
                status,
                reason,
            ) = (
                v44.find_entry_with_guards(
                    levels,
                    ticks,
                    snapshot_utc,
                    PROFILE,
                )
            )

            if (
                status
                == "NEWS_RESET"
            ):

                counters[
                    "news_reset"
                ] += 1

                continue

            if (
                status
                == "SESSION_BLOCK"
            ):

                counters[
                    "session_block"
                ] += 1

                continue

            if (
                status
                == "NOT_TOUCHED"
            ):

                counters[
                    "not_touched"
                ] += 1

                continue

            # ==============================================
            # ONE ENTRY ONLY
            # ==============================================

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

            r2 = result_2r[
                "result"
            ]

            r3 = result_3r[
                "result"
            ]

            if r2 == "WIN":

                counters[
                    "wins_2r"
                ] += 1

            elif r2 == "FAIL:STOP":

                counters[
                    "stops_2r"
                ] += 1

            else:

                counters[
                    "timeouts_2r"
                ] += 1

            if r3 == "WIN":

                counters[
                    "wins_3r"
                ] += 1

            elif r3 == "FAIL:STOP":

                counters[
                    "stops_3r"
                ] += 1

            else:

                counters[
                    "timeouts_3r"
                ] += 1

            entry_time = (
                v41.tick_time(
                    ticks[
                        entry_index
                    ]
                )
            )

            rows.append(
                {
                    "snapshot_jordan": (
                        local_time.isoformat()
                    ),
                    "snapshot_price": (
                        f"{snapshot_price:.2f}"
                    ),
                    "levels": "|".join(
                        f"{float(x['price']):.2f}"
                        for x in levels
                    ),
                    "entry": (
                        f"{entry:.2f}"
                    ),
                    "entry_utc": (
                        entry_time.isoformat()
                    ),
                    "parents": parents,
                    "micro_zones": (
                        micro_zones
                    ),
                    "result_2r": r2,
                    "result_3r": r3,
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
                }
            )

        # ==============================================
        # SAVE EVIDENCE
        # ==============================================

        if rows:

            with CSV_PATH.open(
                "w",
                newline="",
                encoding="utf-8",
            ) as handle:

                writer = csv.DictWriter(
                    handle,
                    fieldnames=list(
                        rows[0].keys()
                    ),
                )

                writer.writeheader()

                writer.writerows(
                    rows
                )

        results_2r = [
            row["result_2r"]
            for row in rows
        ]

        results_3r = [
            row["result_3r"]
            for row in rows
        ]

        mae_2r = [
            float(
                row["mae_2r"]
            )
            for row in rows
        ]

        mfe_2r = [
            float(
                row["mfe_2r"]
            )
            for row in rows
        ]

        mae_3r = [
            float(
                row["mae_3r"]
            )
            for row in rows
        ]

        mfe_3r = [
            float(
                row["mfe_3r"]
            )
            for row in rows
        ]

        avg = lambda values: (
            sum(values) / len(values)
            if values
            else 0.0
        )

        print()
        print("=" * 100)
        print(
            " V4.5 LARGE BLIND HOLDOUT SUMMARY"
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
            f"{counters['duplicates']}"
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
            f"No tick data          : "
            f"{counters['no_tick_data']}"
        )

        print(
            f"Errors                : "
            f"{counters['errors']}"
        )

        print()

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

        print(
            f"2R stops              : "
            f"{counters['stops_2r']}"
        )

        print(
            f"2R timeouts           : "
            f"{counters['timeouts_2r']}"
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

        print(
            f"3R stops              : "
            f"{counters['stops_3r']}"
        )

        print(
            f"3R timeouts           : "
            f"{counters['timeouts_3r']}"
        )

        print()

        print(
            f"Avg MAE 2R            : "
            f"{avg(mae_2r):.2f}"
        )

        print(
            f"Avg MFE 2R            : "
            f"{avg(mfe_2r):.2f}"
        )

        print(
            f"Avg MAE 3R            : "
            f"{avg(mae_3r):.2f}"
        )

        print(
            f"Avg MFE 3R            : "
            f"{avg(mfe_3r):.2f}"
        )

        print()

        print(
            f"Max 2R win streak     : "
            f"{max_streak(results_2r, True)}"
        )

        print(
            f"Max 2R non-win streak : "
            f"{max_streak(results_2r, False)}"
        )

        print(
            f"Max 3R win streak     : "
            f"{max_streak(results_3r, True)}"
        )

        print(
            f"Max 3R non-win streak : "
            f"{max_streak(results_3r, False)}"
        )

        print()

        print(
            f"CSV evidence          : "
            f"{CSV_PATH.resolve()}"
        )

        print()
        print("=" * 100)
        print(
            " V4.5 SAFETY / AUDIT"
        )
        print("=" * 100)

        print(
            "Feb-May 2026 is a new "
            "blind holdout."
        )

        print(
            "STANDARD news profile was "
            "frozen before this test."
        )

        print(
            "Teacher/manual levels were "
            "NOT used."
        )

        print(
            "AI levels are generated only "
            "from data available at snapshot."
        )

        print(
            "Future ticks are loaded only "
            "after AI levels are frozen."
        )

        print(
            "News is checked BEFORE setup "
            "and BEFORE entry."
        )

        print(
            "Setup is cancelled if a news "
            "blackout begins before entry."
        )

        print(
            "Session first-touch guard "
            "remains 30 minutes."
        )

        print(
            "ONE ENTRY ONLY per setup."
        )

        print(
            "SL remains 30 Gold Pips "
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
            " GOLD SCALP AI V4.5 = COMPLETE"
        )
        print("=" * 100)

    finally:

        mt5.shutdown()


if __name__ == "__main__":
    main()
