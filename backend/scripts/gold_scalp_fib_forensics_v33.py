
"""
Gold Scalp AI V3.3
STRICT SNAPSHOT FIB FORENSICS

Purpose:
- Use only fully closed candles available at snapshot.
- Automatically find the nearest FRESH BUY zones.
- Reconstruct the impulse that created each zone.
- Calculate Fib Retracement levels.
- Calculate a STANDARD Trend-Based Fib Extension projection
  for research only.
- Compare teacher levels ONLY AFTER all AI levels are generated.

IMPORTANT:
Trend-Based Fib Extension point C selection in this script is
EXPERIMENTAL until the teacher's exact third-anchor rule is confirmed.

READ ONLY.
NO order_check.
NO order_send.
NO database.
NO runner.
"""

from datetime import timezone

import MetaTrader5 as mt5

from scripts import gold_scalp_htf_discovery_v3 as v3
from scripts import gold_scalp_snapshot_v321 as strict


SYMBOL = "XAUUSD"

TEACHER_LEVELS = [
    4357.0,
    4353.0,
    4345.0,
]

# TradingView-style levels observed in the method.
FIB_LEVELS = (
    0.236,
    0.382,
    0.500,
    0.559,
    0.618,
    0.667,
    0.786,
)

EXT_LEVELS = (
    0.000,
    0.236,
    0.382,
    0.500,
    0.559,
    0.618,
    0.667,
    0.786,
    1.000,
)

MAX_ZONE_DISTANCE = 30.0
MAX_ZONE_WIDTH = 25.0


def get_strict_candles(
    name,
    timeframe,
    count,
    as_of_utc,
):
    rates = strict.strict_closed_rates(
        name,
        timeframe,
        count,
        as_of_utc,
    )

    if not rates:
        return []

    return v3.rates_to_candles(
        rates
    )


def source_index(
    zone,
    candles,
):
    for index, candle in enumerate(
        candles
    ):
        if candle.time == zone.created_at:
            return index

    return None


def reconstruct_impulse(
    zone,
    candles,
):
    """
    Mirrors the current V3 zone detector:

    Base candle = zone.created_at
    Impulse inspection = next 5 fully closed candles.

    BUY:
      A = base low
      B = highest high in next five candles
    """

    index = source_index(
        zone,
        candles,
    )

    if index is None:
        return None

    after = candles[
        index + 1:
        index + 6
    ]

    if len(after) < 3:
        return None

    highest = max(
        enumerate(after),
        key=lambda item: item[1].high,
    )

    relative_index, high_candle = (
        highest
    )

    high_index = (
        index
        + 1
        + relative_index
    )

    a = zone.low
    b = high_candle.high

    if b <= a:
        return None

    return {
        "base_index": index,
        "high_index": high_index,
        "A": a,
        "B": b,
        "base_time": (
            candles[index].time
        ),
        "high_time": (
            high_candle.time
        ),
    }


def fib_retracement_prices(
    a,
    b,
):
    move = b - a

    result = []

    for ratio in FIB_LEVELS:

        price = (
            b
            - move * ratio
        )

        result.append(
            (
                ratio,
                price,
            )
        )

    return result


def find_experimental_c(
    candles,
    high_index,
    a,
    b,
):
    """
    Research-only third point C.

    After B, find the lowest CLOSED candle low
    before the snapshot, using up to the next
    8 closed candles.

    This is NOT yet claimed to be the teacher's
    exact Trend-Based Fib Extension anchor rule.
    """

    future = candles[
        high_index + 1:
        high_index + 9
    ]

    if not future:
        return None

    candidates = [
        candle
        for candle in future
        if (
            candle.low > a
            and candle.low < b
        )
    ]

    if not candidates:
        return None

    candle = min(
        candidates,
        key=lambda c: c.low,
    )

    return {
        "C": candle.low,
        "time": candle.time,
    }


def extension_prices(
    a,
    b,
    c,
):
    """
    Standard three-point projection:

        AB movement
        projected from C

    BUY:
        level = C + (B - A) * ratio
    """

    move = b - a

    result = []

    for ratio in EXT_LEVELS:

        price = (
            c
            + move * ratio
        )

        result.append(
            (
                ratio,
                price,
            )
        )

    return result


def inside(
    price,
    low,
    high,
):
    return (
        low
        <= price
        <= high
    )


def main():

    print()
    print("=" * 90)
    print(
        " GOLD SCALP AI V3.3 - FIB PRECISION FORENSICS"
    )
    print("=" * 90)

    (
        snapshot_local,
        snapshot_utc,
    ) = strict.parse_snapshot()

    print()
    print(
        "Snapshot Jordan :",
        snapshot_local.strftime(
            "%Y-%m-%d %H:%M:%S"
        ),
    )

    if not mt5.initialize():
        raise RuntimeError(
            f"MT5 init failed: "
            f"{mt5.last_error()}"
        )

    try:

        if not mt5.symbol_select(
            SYMBOL,
            True,
        ):
            raise RuntimeError(
                "Cannot select XAUUSD."
            )

        quote = strict.historical_tick(
            snapshot_utc
        )

        snapshot_price = (
            quote["mid"]
        )

        print(
            f"Snapshot MID    : "
            f"{snapshot_price:.2f}"
        )

        print(
            f"Quote source    : "
            f"{quote['source']}"
        )

        (
            zones,
            audit,
        ) = strict.discover_snapshot(
            snapshot_utc,
            snapshot_price,
        )

        print()
        print("=" * 90)
        print(
            " STRICT DATA AUDIT"
        )
        print("=" * 90)

        for (
            name,
            count,
            last_time,
            zone_count,
        ) in audit:

            print(
                f"{name:<3} "
                f"candles={count:<4} "
                f"last_closed_open="
                f"{last_time:%Y-%m-%d %H:%M} UTC "
                f"zones={zone_count}"
            )

        fresh_buy = []

        for zone in zones:

            if zone.direction != "BUY":
                continue

            if not zone.fresh:
                continue

            if zone.width > MAX_ZONE_WIDTH:
                continue

            if zone.high > snapshot_price + 2.0:
                continue

            distance = (
                snapshot_price
                - zone.high
            )

            if (
                distance < 0
                or distance > MAX_ZONE_DISTANCE
            ):
                continue

            fresh_buy.append(
                zone
            )

        fresh_buy.sort(
            key=lambda zone: (
                snapshot_price
                - zone.high,
                -zone.score,
            )
        )

        print()
        print("=" * 90)
        print(
            " NEAREST FRESH BUY ZONES AT SNAPSHOT"
        )
        print("=" * 90)

        for index, zone in enumerate(
            fresh_buy[:8],
            start=1,
        ):

            print()
            print(
                f"ZONE #{index:02d}"
            )

            print(
                f"TF          : "
                f"{zone.timeframe}"
            )

            print(
                f"Range       : "
                f"{zone.low:.2f}"
                f" -> "
                f"{zone.high:.2f}"
            )

            print(
                f"Mid         : "
                f"{zone.midpoint:.2f}"
            )

            print(
                f"Distance    : "
                f"${snapshot_price - zone.high:.2f}"
            )

            print(
                f"Created UTC : "
                f"{zone.created_at:%Y-%m-%d %H:%M}"
            )

            print(
                "Existing fib: "
                + (
                    ", ".join(
                        f"{x:.3f}"
                        for x
                        in zone.fib_hits
                    )
                    if zone.fib_hits
                    else "NONE"
                )
            )

        generated = []

        # --------------------------------------------------
        # Only H1/H4 are used for this forensic step.
        # --------------------------------------------------

        candles_by_tf = {
            "H1": get_strict_candles(
                "H1",
                mt5.TIMEFRAME_H1,
                650,
                snapshot_utc,
            ),
            "H4": get_strict_candles(
                "H4",
                mt5.TIMEFRAME_H4,
                350,
                snapshot_utc,
            ),
        }

        print()
        print("=" * 90)
        print(
            " FIB FORENSICS"
        )
        print("=" * 90)

        for number, zone in enumerate(
            fresh_buy[:6],
            start=1,
        ):

            candles = candles_by_tf.get(
                zone.timeframe
            )

            if not candles:
                continue

            impulse = reconstruct_impulse(
                zone,
                candles,
            )

            if impulse is None:
                continue

            a = impulse["A"]
            b = impulse["B"]

            print()
            print("-" * 90)

            print(
                f"ZONE #{number:02d} "
                f"{zone.timeframe} "
                f"{zone.low:.2f}"
                f" -> "
                f"{zone.high:.2f}"
            )

            print(
                f"A low       : "
                f"{a:.2f} "
                f"@ "
                f"{impulse['base_time']:%m-%d %H:%M} UTC"
            )

            print(
                f"B high      : "
                f"{b:.2f} "
                f"@ "
                f"{impulse['high_time']:%m-%d %H:%M} UTC"
            )

            print(
                f"AB move     : "
                f"${b - a:.2f}"
            )

            print()
            print(
                "Fib Retracement:"
            )

            for ratio, price in (
                fib_retracement_prices(
                    a,
                    b,
                )
            ):

                in_zone = inside(
                    price,
                    zone.low,
                    zone.high,
                )

                flag = (
                    " <-- INSIDE ZONE"
                    if in_zone
                    else ""
                )

                print(
                    f"  {ratio:>5.3f}"
                    f" = "
                    f"{price:.2f}"
                    f"{flag}"
                )

                generated.append(
                    {
                        "type": "RETRACEMENT",
                        "ratio": ratio,
                        "price": price,
                        "zone": zone,
                    }
                )

            c_data = (
                find_experimental_c(
                    candles,
                    impulse[
                        "high_index"
                    ],
                    a,
                    b,
                )
            )

            if c_data is None:

                print()
                print(
                    "Trend-Based Extension:"
                )

                print(
                    "  No valid closed pullback C "
                    "found with current research rule."
                )

                continue

            c = c_data["C"]

            print()
            print(
                "Trend-Based Fib Extension "
                "(EXPERIMENTAL C):"
            )

            print(
                f"C pullback  : "
                f"{c:.2f} "
                f"@ "
                f"{c_data['time']:%m-%d %H:%M} UTC"
            )

            for ratio, price in (
                extension_prices(
                    a,
                    b,
                    c,
                )
            ):

                in_zone = inside(
                    price,
                    zone.low,
                    zone.high,
                )

                flag = (
                    " <-- INSIDE ZONE"
                    if in_zone
                    else ""
                )

                print(
                    f"  {ratio:>5.3f}"
                    f" = "
                    f"{price:.2f}"
                    f"{flag}"
                )

                generated.append(
                    {
                        "type": "EXTENSION",
                        "ratio": ratio,
                        "price": price,
                        "zone": zone,
                    }
                )

        # ==================================================
        # Teacher levels ONLY enter here.
        # ==================================================

        print()
        print("=" * 90)
        print(
            " TEACHER COMPARISON - AFTER FIB GENERATION"
        )
        print("=" * 90)

        if not generated:

            print(
                "No generated Fib prices."
            )

        else:

            for teacher in (
                TEACHER_LEVELS
            ):

                nearest = min(
                    generated,
                    key=lambda item: abs(
                        item["price"]
                        - teacher
                    ),
                )

                print()
                print(
                    f"Teacher     : "
                    f"{teacher:.2f}"
                )

                print(
                    f"Nearest AI  : "
                    f"{nearest['price']:.2f}"
                )

                print(
                    f"Difference  : "
                    f"${abs(nearest['price'] - teacher):.2f}"
                )

                print(
                    f"Tool        : "
                    f"{nearest['type']}"
                )

                print(
                    f"Ratio       : "
                    f"{nearest['ratio']:.3f}"
                )

                print(
                    f"Source zone : "
                    f"{nearest['zone'].timeframe} "
                    f"{nearest['zone'].low:.2f}"
                    f" -> "
                    f"{nearest['zone'].high:.2f}"
                )

        print()
        print("=" * 90)
        print(
            " V3.3 NOTES"
        )
        print("=" * 90)

        print(
            "STRICT CLOSED-CANDLE SNAPSHOT ONLY."
        )

        print(
            "TEACHER LEVELS NOT USED FOR "
            "ZONE/FIB GENERATION."
        )

        print(
            "FIB RETRACEMENT IS DIAGNOSTIC."
        )

        print(
            "TREND-BASED FIB EXTENSION C ANCHOR "
            "IS EXPERIMENTAL UNTIL TEACHER RULE "
            "IS FULLY CONFIRMED."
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
        print("=" * 90)
        print(
            " GOLD SCALP AI V3.3 = COMPLETE"
        )
        print("=" * 90)

    finally:
        mt5.shutdown()


if __name__ == "__main__":
    main()
