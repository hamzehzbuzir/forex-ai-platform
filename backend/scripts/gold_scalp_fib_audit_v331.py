
"""
Gold Scalp AI V3.3.1
STRICT FIB AUDIT

Purpose:
- Re-test Fib precision without counting extension 0.000.
- Separate Fib Retracement from Trend-Based Fib Extension.
- Scan all nearby fresh H1/H4 BUY zones.
- Teacher levels are comparison-only.

READ ONLY.
"""

import MetaTrader5 as mt5

from scripts import gold_scalp_htf_discovery_v3 as v3
from scripts import gold_scalp_snapshot_v321 as strict
from scripts import gold_scalp_fib_forensics_v33 as v33


SYMBOL = "XAUUSD"

TEACHER_LEVELS = [
    4357.0,
    4353.0,
    4345.0,
]

MAX_DISTANCE = 35.0
MAX_WIDTH = 25.0


def main():

    print()
    print("=" * 90)
    print(" GOLD SCALP AI V3.3.1 - STRICT FIB AUDIT")
    print("=" * 90)

    local_time, snapshot_utc = (
        strict.parse_snapshot()
    )

    if not mt5.initialize():
        raise RuntimeError(
            f"MT5 init failed: {mt5.last_error()}"
        )

    try:

        mt5.symbol_select(
            SYMBOL,
            True,
        )

        quote = strict.historical_tick(
            snapshot_utc
        )

        snapshot_price = quote["mid"]

        print()
        print(
            "Snapshot Jordan :",
            local_time.strftime(
                "%Y-%m-%d %H:%M:%S"
            ),
        )

        print(
            f"Snapshot MID    : "
            f"{snapshot_price:.2f}"
        )

        zones, _ = (
            strict.discover_snapshot(
                snapshot_utc,
                snapshot_price,
            )
        )

        candles_by_tf = {
            "H1": v33.get_strict_candles(
                "H1",
                mt5.TIMEFRAME_H1,
                650,
                snapshot_utc,
            ),
            "H4": v33.get_strict_candles(
                "H4",
                mt5.TIMEFRAME_H4,
                350,
                snapshot_utc,
            ),
        }

        candidates = []

        for zone in zones:

            if zone.direction != "BUY":
                continue

            if zone.timeframe not in {
                "H1",
                "H4",
            }:
                continue

            if not zone.fresh:
                continue

            if zone.width > MAX_WIDTH:
                continue

            if zone.high > snapshot_price + 2:
                continue

            distance = (
                snapshot_price
                - zone.high
            )

            if (
                distance < 0
                or distance > MAX_DISTANCE
            ):
                continue

            candidates.append(
                zone
            )

        candidates.sort(
            key=lambda z: (
                snapshot_price - z.high,
                -z.score,
            )
        )

        retracement = []
        extension = []
        structural = []

        for zone in candidates:

            candles = candles_by_tf[
                zone.timeframe
            ]

            impulse = (
                v33.reconstruct_impulse(
                    zone,
                    candles,
                )
            )

            if impulse is None:
                continue

            a = impulse["A"]
            b = impulse["B"]

            # ----------------------------------
            # FIB RETRACEMENT
            # ----------------------------------

            for ratio, price in (
                v33.fib_retracement_prices(
                    a,
                    b,
                )
            ):

                retracement.append(
                    {
                        "price": price,
                        "ratio": ratio,
                        "tf": zone.timeframe,
                        "low": zone.low,
                        "high": zone.high,
                        "created": zone.created_at,
                    }
                )

            # ----------------------------------
            # STRUCTURAL ZONE ANCHORS
            # ----------------------------------

            structural.extend(
                [
                    {
                        "price": zone.high,
                        "type": "ZONE_HIGH",
                        "tf": zone.timeframe,
                        "low": zone.low,
                        "high": zone.high,
                    },
                    {
                        "price": zone.midpoint,
                        "type": "ZONE_MID",
                        "tf": zone.timeframe,
                        "low": zone.low,
                        "high": zone.high,
                    },
                    {
                        "price": zone.low,
                        "type": "ZONE_LOW",
                        "tf": zone.timeframe,
                        "low": zone.low,
                        "high": zone.high,
                    },
                ]
            )

            # ----------------------------------
            # EXPERIMENTAL EXTENSION
            # ----------------------------------

            c_data = (
                v33.find_experimental_c(
                    candles,
                    impulse[
                        "high_index"
                    ],
                    a,
                    b,
                )
            )

            if c_data is None:
                continue

            c = c_data["C"]

            for ratio, price in (
                v33.extension_prices(
                    a,
                    b,
                    c,
                )
            ):

                # IMPORTANT:
                # 0.000 == point C itself.
                # Do not count it as an
                # extension-level match.
                if ratio == 0.000:
                    continue

                extension.append(
                    {
                        "price": price,
                        "ratio": ratio,
                        "tf": zone.timeframe,
                        "low": zone.low,
                        "high": zone.high,
                        "C": c,
                    }
                )

        print()
        print("=" * 90)
        print(" FRESH ZONES USED")
        print("=" * 90)

        for i, zone in enumerate(
            candidates,
            start=1,
        ):

            print(
                f"#{i:02d} "
                f"{zone.timeframe} "
                f"{zone.low:.2f}"
                f" -> "
                f"{zone.high:.2f} "
                f"mid={zone.midpoint:.2f} "
                f"created="
                f"{zone.created_at:%m-%d %H:%M}"
            )

        print()
        print("=" * 90)
        print(
            " TEACHER COMPARISON - "
            "RETRACEMENT ONLY"
        )
        print("=" * 90)

        for teacher in TEACHER_LEVELS:

            nearest = sorted(
                retracement,
                key=lambda x: abs(
                    x["price"]
                    - teacher
                ),
            )[:5]

            print()
            print(
                f"Teacher = "
                f"{teacher:.2f}"
            )

            for rank, item in enumerate(
                nearest,
                start=1,
            ):

                print(
                    f"  #{rank} "
                    f"AI={item['price']:.2f} "
                    f"diff=$"
                    f"{abs(item['price'] - teacher):.2f} "
                    f"ratio="
                    f"{item['ratio']:.3f} "
                    f"TF={item['tf']} "
                    f"zone="
                    f"{item['low']:.2f}"
                    f"->{item['high']:.2f}"
                )

        print()
        print("=" * 90)
        print(
            " TEACHER COMPARISON - "
            "STRUCTURAL LEVELS"
        )
        print("=" * 90)

        for teacher in TEACHER_LEVELS:

            nearest = sorted(
                structural,
                key=lambda x: abs(
                    x["price"]
                    - teacher
                ),
            )[:5]

            print()
            print(
                f"Teacher = "
                f"{teacher:.2f}"
            )

            for rank, item in enumerate(
                nearest,
                start=1,
            ):

                print(
                    f"  #{rank} "
                    f"AI={item['price']:.2f} "
                    f"diff=$"
                    f"{abs(item['price'] - teacher):.2f} "
                    f"{item['type']} "
                    f"TF={item['tf']} "
                    f"zone="
                    f"{item['low']:.2f}"
                    f"->{item['high']:.2f}"
                )

        print()
        print("=" * 90)
        print(
            " TEACHER COMPARISON - "
            "NONZERO EXTENSION ONLY"
        )
        print("=" * 90)

        for teacher in TEACHER_LEVELS:

            nearest = sorted(
                extension,
                key=lambda x: abs(
                    x["price"]
                    - teacher
                ),
            )[:5]

            print()
            print(
                f"Teacher = "
                f"{teacher:.2f}"
            )

            if not nearest:
                print(
                    "  NO EXTENSION RESULT"
                )
                continue

            for rank, item in enumerate(
                nearest,
                start=1,
            ):

                print(
                    f"  #{rank} "
                    f"AI={item['price']:.2f} "
                    f"diff=$"
                    f"{abs(item['price'] - teacher):.2f} "
                    f"ratio="
                    f"{item['ratio']:.3f} "
                    f"TF={item['tf']} "
                    f"C={item['C']:.2f}"
                )

        print()
        print("=" * 90)
        print(" AUDIT")
        print("=" * 90)

        print(
            "Extension 0.000 excluded."
        )

        print(
            "Teacher levels used only "
            "after generation."
        )

        print(
            "Trend-Based Fib Extension "
            "C remains experimental."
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
            " GOLD SCALP AI V3.3.1 = COMPLETE"
        )
        print("=" * 90)

    finally:
        mt5.shutdown()


if __name__ == "__main__":
    main()
