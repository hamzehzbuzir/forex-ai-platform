
"""
Gold Scalp AI V2
HTF Supply / Demand Candidate Discovery

READ ONLY.

Purpose:
- Scan XAUUSD higher timeframes.
- Detect candidate demand/supply areas that preceded a strong move.
- Check whether the area was revisited/tested later.
- Compare discovered candidates AFTER discovery with teacher/manual levels.

NO ORDER_CHECK
NO ORDER_SEND
NO DATABASE WRITE
NO RUNNER
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from statistics import median
from typing import List

import MetaTrader5 as mt5


SYMBOL = "XAUUSD"

# IMPORTANT:
# These are NOT used to generate zones.
# They are comparison references only AFTER discovery.
TEACHER_LEVELS = [
    4357.0,
    4353.0,
    4345.0,
]


TIMEFRAMES = [
    ("W1", mt5.TIMEFRAME_W1, 80),
    ("D1", mt5.TIMEFRAME_D1, 180),
    ("H4", mt5.TIMEFRAME_H4, 300),
    ("H1", mt5.TIMEFRAME_H1, 500),
]


@dataclass
class Candle:
    time: datetime
    open: float
    high: float
    low: float
    close: float

    @property
    def body(self):
        return abs(self.close - self.open)

    @property
    def range(self):
        return self.high - self.low

    @property
    def bullish(self):
        return self.close > self.open

    @property
    def bearish(self):
        return self.close < self.open


@dataclass
class ZoneCandidate:
    timeframe: str
    direction: str

    low: float
    high: float
    midpoint: float

    created_at: datetime

    displacement_score: float
    broke_structure: bool

    test_count: int
    fresh: bool

    distance_from_market: float


def rates_to_candles(rates) -> List[Candle]:
    candles = []

    for row in rates:
        candles.append(
            Candle(
                time=datetime.fromtimestamp(
                    int(row["time"]),
                    tz=timezone.utc,
                ),
                open=float(row["open"]),
                high=float(row["high"]),
                low=float(row["low"]),
                close=float(row["close"]),
            )
        )

    return candles


def detect_candidates(
    timeframe_name: str,
    candles: List[Candle],
    current_price: float,
) -> List[ZoneCandidate]:

    if len(candles) < 30:
        return []

    candidates = []

    ranges = [
        c.range
        for c in candles
        if c.range > 0
    ]

    if not ranges:
        return []

    typical_range = median(ranges[-100:])

    if typical_range <= 0:
        return []

    # We inspect a base candle followed by an impulse.
    #
    # This is intentionally a candidate detector,
    # NOT the final teacher strategy.
    for i in range(
        12,
        len(candles) - 4,
    ):

        base = candles[i]

        prev = candles[
            max(0, i - 10):i
        ]

        after = candles[
            i + 1:i + 4
        ]

        if not prev or len(after) < 2:
            continue

        previous_high = max(
            x.high for x in prev
        )

        previous_low = min(
            x.low for x in prev
        )

        move_high = max(
            x.high for x in after
        )

        move_low = min(
            x.low for x in after
        )

        bullish_distance = (
            move_high - base.high
        )

        bearish_distance = (
            base.low - move_low
        )

        bullish_score = (
            bullish_distance
            / typical_range
        )

        bearish_score = (
            bearish_distance
            / typical_range
        )

        bullish_break = (
            move_high > previous_high
        )

        bearish_break = (
            move_low < previous_low
        )

        # --------------------------------------------------
        # DEMAND CANDIDATE
        # Base before strong bullish displacement.
        # --------------------------------------------------

        if (
            bullish_score >= 1.5
            and bullish_break
        ):

            # Conservative demand area:
            # base candle low -> upper body edge.
            zone_low = base.low

            zone_high = max(
                base.open,
                base.close,
            )

            if zone_high > zone_low:

                later = candles[
                    i + 4:
                ]

                test_count = 0

                for c in later:
                    if (
                        c.low <= zone_high
                        and c.high >= zone_low
                    ):
                        test_count += 1

                midpoint = (
                    zone_low
                    + zone_high
                ) / 2.0

                candidates.append(
                    ZoneCandidate(
                        timeframe=timeframe_name,
                        direction="BUY",
                        low=zone_low,
                        high=zone_high,
                        midpoint=midpoint,
                        created_at=base.time,
                        displacement_score=(
                            bullish_score
                        ),
                        broke_structure=True,
                        test_count=test_count,
                        fresh=(
                            test_count == 0
                        ),
                        distance_from_market=abs(
                            current_price
                            - midpoint
                        ),
                    )
                )

        # --------------------------------------------------
        # SUPPLY CANDIDATE
        # Base before strong bearish displacement.
        # --------------------------------------------------

        if (
            bearish_score >= 1.5
            and bearish_break
        ):

            zone_low = min(
                base.open,
                base.close,
            )

            zone_high = base.high

            if zone_high > zone_low:

                later = candles[
                    i + 4:
                ]

                test_count = 0

                for c in later:
                    if (
                        c.low <= zone_high
                        and c.high >= zone_low
                    ):
                        test_count += 1

                midpoint = (
                    zone_low
                    + zone_high
                ) / 2.0

                candidates.append(
                    ZoneCandidate(
                        timeframe=timeframe_name,
                        direction="SELL",
                        low=zone_low,
                        high=zone_high,
                        midpoint=midpoint,
                        created_at=base.time,
                        displacement_score=(
                            bearish_score
                        ),
                        broke_structure=True,
                        test_count=test_count,
                        fresh=(
                            test_count == 0
                        ),
                        distance_from_market=abs(
                            current_price
                            - midpoint
                        ),
                    )
                )

    return candidates


def main():

    print()
    print("=" * 78)
    print(" GOLD SCALP AI V2 - HTF ZONE DISCOVERY")
    print(" READ ONLY")
    print("=" * 78)
    print()

    if not mt5.initialize():

        raise RuntimeError(
            f"MT5 initialize failed: "
            f"{mt5.last_error()}"
        )

    try:

        account = mt5.account_info()

        if account is None:
            raise RuntimeError(
                "MT5 account not available."
            )

        terminal = mt5.terminal_info()

        if (
            terminal is None
            or not terminal.connected
        ):
            raise RuntimeError(
                "MT5 terminal not connected."
            )

        if not mt5.symbol_select(
            SYMBOL,
            True,
        ):
            raise RuntimeError(
                f"Could not select {SYMBOL}"
            )

        tick = mt5.symbol_info_tick(
            SYMBOL
        )

        if tick is None:
            raise RuntimeError(
                "Could not read XAUUSD tick."
            )

        current_price = (
            float(tick.bid)
            + float(tick.ask)
        ) / 2.0

        print(
            f"Account       : ****"
            f"{str(account.login)[-4:]}"
        )

        print(
            f"Symbol        : {SYMBOL}"
        )

        print(
            f"Current BID   : {tick.bid:.2f}"
        )

        print(
            f"Current ASK   : {tick.ask:.2f}"
        )

        print(
            f"Mid price     : "
            f"{current_price:.2f}"
        )

        print()

        all_candidates = []

        for (
            name,
            timeframe,
            count,
        ) in TIMEFRAMES:

            rates = mt5.copy_rates_from_pos(
                SYMBOL,
                timeframe,
                0,
                count,
            )

            if (
                rates is None
                or len(rates) == 0
            ):
                print(
                    f"{name}: NO DATA"
                )
                continue

            candles = rates_to_candles(
                rates
            )

            candidates = detect_candidates(
                timeframe_name=name,
                candles=candles,
                current_price=current_price,
            )

            all_candidates.extend(
                candidates
            )

            print(
                f"{name:<3} candles="
                f"{len(candles):<4} "
                f"candidates="
                f"{len(candidates)}"
            )

        print()
        print("=" * 78)
        print(
            " NEAREST BUY / DEMAND CANDIDATES"
        )
        print("=" * 78)

        buy_candidates = [
            z
            for z in all_candidates
            if z.direction == "BUY"
        ]

        buy_candidates.sort(
            key=lambda z: (
                z.distance_from_market,
                -z.displacement_score,
            )
        )

        for index, zone in enumerate(
            buy_candidates[:15],
            start=1,
        ):

            state = (
                "FRESH"
                if zone.fresh
                else f"TESTED x{zone.test_count}"
            )

            print()
            print(
                f"#{index:02d} "
                f"{zone.timeframe} BUY"
            )

            print(
                f"Zone      : "
                f"{zone.low:.2f}"
                f" -> "
                f"{zone.high:.2f}"
            )

            print(
                f"Mid       : "
                f"{zone.midpoint:.2f}"
            )

            print(
                f"State     : {state}"
            )

            print(
                f"Impulse   : "
                f"{zone.displacement_score:.2f}x"
            )

            print(
                f"Break     : "
                f"{'YES' if zone.broke_structure else 'NO'}"
            )

            print(
                f"Created   : "
                f"{zone.created_at:%Y-%m-%d %H:%M}"
            )

            print(
                f"Distance  : "
                f"${zone.distance_from_market:.2f}"
            )

        print()
        print("=" * 78)
        print(
            " TEACHER LEVEL COMPARISON"
        )
        print("=" * 78)

        if not buy_candidates:

            print(
                "No BUY candidates discovered."
            )

        else:

            for teacher in TEACHER_LEVELS:

                nearest = min(
                    buy_candidates,
                    key=lambda z: abs(
                        z.midpoint
                        - teacher
                    ),
                )

                midpoint_distance = abs(
                    nearest.midpoint
                    - teacher
                )

                # Distance to zone itself.
                if (
                    nearest.low
                    <= teacher
                    <= nearest.high
                ):
                    zone_distance = 0.0

                elif teacher < nearest.low:
                    zone_distance = (
                        nearest.low
                        - teacher
                    )

                else:
                    zone_distance = (
                        teacher
                        - nearest.high
                    )

                print()
                print(
                    f"Teacher level : "
                    f"{teacher:.2f}"
                )

                print(
                    f"Nearest zone  : "
                    f"{nearest.timeframe} BUY "
                    f"{nearest.low:.2f}"
                    f" -> "
                    f"{nearest.high:.2f}"
                )

                print(
                    f"Nearest mid   : "
                    f"{nearest.midpoint:.2f}"
                )

                print(
                    f"Mid distance  : "
                    f"${midpoint_distance:.2f}"
                )

                print(
                    f"Zone distance : "
                    f"${zone_distance:.2f}"
                )

                print(
                    f"State         : "
                    + (
                        "FRESH"
                        if nearest.fresh
                        else (
                            "TESTED x"
                            f"{nearest.test_count}"
                        )
                    )
                )

        print()
        print("=" * 78)
        print(
            " IMPORTANT"
        )
        print("=" * 78)

        print(
            "These are CANDIDATE zones only."
        )

        print(
            "They are NOT trade signals."
        )

        print(
            "Teacher levels were used only "
            "for comparison AFTER discovery."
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
        print("=" * 78)
        print(
            " GOLD SCALP AI V2 = COMPLETE"
        )
        print("=" * 78)

    finally:
        mt5.shutdown()


if __name__ == "__main__":
    main()
