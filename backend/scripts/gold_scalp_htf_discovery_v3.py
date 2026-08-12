
"""
Gold Scalp AI V3
HTF Zone Discovery + Freshness + Fib Context + Confluence

READ ONLY.

NO order_check
NO order_send
NO database
NO runner
NO live-money execution

Teacher/manual levels are used ONLY AFTER discovery for comparison.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from statistics import median
from typing import List

import MetaTrader5 as mt5


SYMBOL = "XAUUSD"

# Comparison only.
# NEVER used to create/rank zones.
TEACHER_LEVELS = [
    4357.0,
    4353.0,
    4345.0,
]


TIMEFRAMES = [
    ("W1", mt5.TIMEFRAME_W1, 80, 4.0),
    ("D1", mt5.TIMEFRAME_D1, 180, 3.0),
    ("H4", mt5.TIMEFRAME_H4, 350, 2.0),
    ("H1", mt5.TIMEFRAME_H1, 650, 1.0),
]


# Fib Retracement context.
#
# These are analysis levels only.
# They DO NOT directly trigger a trade.
FIB_RATIOS = (
    0.500,
    0.559,
    0.618,
    0.667,
    0.786,
)


@dataclass
class Candle:
    time: datetime
    open: float
    high: float
    low: float
    close: float

    @property
    def body_low(self):
        return min(
            self.open,
            self.close,
        )

    @property
    def body_high(self):
        return max(
            self.open,
            self.close,
        )

    @property
    def body(self):
        return abs(
            self.close
            - self.open
        )

    @property
    def range(self):
        return (
            self.high
            - self.low
        )


@dataclass
class ZoneCandidate:
    timeframe: str
    direction: str

    low: float
    high: float
    midpoint: float
    width: float

    created_at: datetime

    displacement_score: float
    broke_structure: bool

    real_retests: int
    fresh: bool

    fib_hits: list[float] = field(
        default_factory=list
    )

    fib_confluence: bool = False

    distance_from_market: float = 0.0

    score: float = 0.0


@dataclass
class ZoneCluster:
    direction: str

    low: float
    high: float
    midpoint: float

    members: list[ZoneCandidate]

    fresh_members: int
    fib_members: int

    timeframe_count: int
    score: float


def rates_to_candles(
    rates,
) -> List[Candle]:

    result = []

    for row in rates:

        result.append(
            Candle(
                time=datetime.fromtimestamp(
                    int(row["time"]),
                    tz=timezone.utc,
                ),
                open=float(
                    row["open"]
                ),
                high=float(
                    row["high"]
                ),
                low=float(
                    row["low"]
                ),
                close=float(
                    row["close"]
                ),
            )
        )

    return result


def overlaps(
    low_a,
    high_a,
    low_b,
    high_b,
):
    return (
        low_a <= high_b
        and high_a >= low_b
    )


def real_retest_count(
    candles,
    start_index,
    zone_low,
    zone_high,
    typical_range,
    direction,
):
    """
    A retest is counted ONLY after price has clearly
    departed the zone, then later comes back into it.

    This avoids V2's mistake where consecutive candles
    inside the original base counted as multiple tests.
    """

    departure_buffer = max(
        typical_range * 0.25,
        (zone_high - zone_low) * 0.25,
    )

    departed = False
    inside_previous = False
    retests = 0

    for candle in candles[
        start_index:
    ]:

        inside = overlaps(
            candle.low,
            candle.high,
            zone_low,
            zone_high,
        )

        if direction == "BUY":

            if (
                candle.low
                > zone_high
                + departure_buffer
            ):
                departed = True

        else:

            if (
                candle.high
                < zone_low
                - departure_buffer
            ):
                departed = True

        if (
            departed
            and inside
            and not inside_previous
        ):
            retests += 1

            # Must leave again before
            # another retest can count.
            departed = False

        inside_previous = inside

    return retests


def fib_retracement_hits_buy(
    impulse_low,
    impulse_high,
    zone_low,
    zone_high,
):

    move = (
        impulse_high
        - impulse_low
    )

    if move <= 0:
        return []

    hits = []

    for ratio in FIB_RATIOS:

        price = (
            impulse_high
            - move * ratio
        )

        if (
            zone_low
            <= price
            <= zone_high
        ):
            hits.append(
                ratio
            )

    return hits


def fib_retracement_hits_sell(
    impulse_high,
    impulse_low,
    zone_low,
    zone_high,
):

    move = (
        impulse_high
        - impulse_low
    )

    if move <= 0:
        return []

    hits = []

    for ratio in FIB_RATIOS:

        price = (
            impulse_low
            + move * ratio
        )

        if (
            zone_low
            <= price
            <= zone_high
        ):
            hits.append(
                ratio
            )

    return hits


def candidate_score(
    zone,
):

    score = 0.0

    # Freshness has strong priority.
    if zone.fresh:
        score += 4.0
    else:
        score -= (
            1.25
            * zone.real_retests
        )

    if zone.broke_structure:
        score += 2.0

    score += min(
        zone.displacement_score,
        4.0,
    )

    if zone.fib_confluence:
        score += 2.0

    # Precision preference.
    if zone.width <= 5.0:
        score += 2.0

    elif zone.width <= 10.0:
        score += 1.0

    elif zone.width >= 20.0:
        score -= 2.0

    return score


def detect_candidates(
    timeframe_name,
    candles,
    current_price,
    max_width_factor,
):

    if len(candles) < 40:
        return []

    historical_ranges = [
        c.range
        for c in candles
        if c.range > 0
    ]

    if not historical_ranges:
        return []

    typical_range = median(
        historical_ranges[-150:]
    )

    if typical_range <= 0:
        return []

    candidates = []

    for i in range(
        15,
        len(candles) - 7,
    ):

        base = candles[i]

        prev = candles[
            i - 12:i
        ]

        impulse = candles[
            i + 1:i + 6
        ]

        if (
            not prev
            or len(impulse) < 3
        ):
            continue

        previous_high = max(
            c.high
            for c in prev
        )

        previous_low = min(
            c.low
            for c in prev
        )

        impulse_high = max(
            c.high
            for c in impulse
        )

        impulse_low = min(
            c.low
            for c in impulse
        )

        bullish_distance = (
            impulse_high
            - base.high
        )

        bearish_distance = (
            base.low
            - impulse_low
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
            impulse_high
            > previous_high
        )

        bearish_break = (
            impulse_low
            < previous_low
        )

        # ==================================================
        # DEMAND / BUY
        # ==================================================

        if (
            bullish_score >= 1.5
            and bullish_break
        ):

            # Precision approximation:
            # Low of base -> top of body.
            zone_low = base.low

            zone_high = (
                base.body_high
            )

            width = (
                zone_high
                - zone_low
            )

            # Reject unusably wide zones.
            max_width = (
                typical_range
                * max_width_factor
            )

            if (
                width > 0
                and width
                <= max_width
            ):

                retests = (
                    real_retest_count(
                        candles,
                        i + 6,
                        zone_low,
                        zone_high,
                        typical_range,
                        "BUY",
                    )
                )

                fib_hits = (
                    fib_retracement_hits_buy(
                        impulse_low=base.low,
                        impulse_high=impulse_high,
                        zone_low=zone_low,
                        zone_high=zone_high,
                    )
                )

                midpoint = (
                    zone_low
                    + zone_high
                ) / 2.0

                zone = ZoneCandidate(
                    timeframe=timeframe_name,
                    direction="BUY",
                    low=zone_low,
                    high=zone_high,
                    midpoint=midpoint,
                    width=width,
                    created_at=base.time,
                    displacement_score=(
                        bullish_score
                    ),
                    broke_structure=True,
                    real_retests=retests,
                    fresh=(
                        retests == 0
                    ),
                    fib_hits=fib_hits,
                    fib_confluence=bool(
                        fib_hits
                    ),
                    distance_from_market=abs(
                        current_price
                        - midpoint
                    ),
                )

                zone.score = (
                    candidate_score(
                        zone
                    )
                )

                candidates.append(
                    zone
                )

        # ==================================================
        # SUPPLY / SELL
        # ==================================================

        if (
            bearish_score >= 1.5
            and bearish_break
        ):

            zone_low = (
                base.body_low
            )

            zone_high = (
                base.high
            )

            width = (
                zone_high
                - zone_low
            )

            max_width = (
                typical_range
                * max_width_factor
            )

            if (
                width > 0
                and width
                <= max_width
            ):

                retests = (
                    real_retest_count(
                        candles,
                        i + 6,
                        zone_low,
                        zone_high,
                        typical_range,
                        "SELL",
                    )
                )

                fib_hits = (
                    fib_retracement_hits_sell(
                        impulse_high=base.high,
                        impulse_low=impulse_low,
                        zone_low=zone_low,
                        zone_high=zone_high,
                    )
                )

                midpoint = (
                    zone_low
                    + zone_high
                ) / 2.0

                zone = ZoneCandidate(
                    timeframe=timeframe_name,
                    direction="SELL",
                    low=zone_low,
                    high=zone_high,
                    midpoint=midpoint,
                    width=width,
                    created_at=base.time,
                    displacement_score=(
                        bearish_score
                    ),
                    broke_structure=True,
                    real_retests=retests,
                    fresh=(
                        retests == 0
                    ),
                    fib_hits=fib_hits,
                    fib_confluence=bool(
                        fib_hits
                    ),
                    distance_from_market=abs(
                        current_price
                        - midpoint
                    ),
                )

                zone.score = (
                    candidate_score(
                        zone
                    )
                )

                candidates.append(
                    zone
                )

    return candidates


def build_clusters(
    zones,
):

    zones = sorted(
        zones,
        key=lambda z: z.low,
    )

    groups = []

    for zone in zones:

        matched = None

        for group in groups:

            if overlaps(
                zone.low,
                zone.high,
                group["low"],
                group["high"],
            ):
                matched = group
                break

        if matched is None:

            groups.append(
                {
                    "low": zone.low,
                    "high": zone.high,
                    "members": [zone],
                }
            )

        else:

            matched["low"] = min(
                matched["low"],
                zone.low,
            )

            matched["high"] = max(
                matched["high"],
                zone.high,
            )

            matched[
                "members"
            ].append(
                zone
            )

    clusters = []

    for group in groups:

        members = group[
            "members"
        ]

        low = group["low"]
        high = group["high"]

        midpoint = (
            low + high
        ) / 2.0

        fresh_members = sum(
            1
            for z in members
            if z.fresh
        )

        fib_members = sum(
            1
            for z in members
            if z.fib_confluence
        )

        timeframe_count = len(
            {
                z.timeframe
                for z in members
            }
        )

        score = sum(
            z.score
            for z in members
        )

        # Cross-timeframe confluence bonus.
        score += (
            timeframe_count
            * 2.0
        )

        # Multiple fresh zones overlapping.
        score += (
            fresh_members
            * 1.5
        )

        clusters.append(
            ZoneCluster(
                direction=members[
                    0
                ].direction,
                low=low,
                high=high,
                midpoint=midpoint,
                members=members,
                fresh_members=(
                    fresh_members
                ),
                fib_members=(
                    fib_members
                ),
                timeframe_count=(
                    timeframe_count
                ),
                score=score,
            )
        )

    return clusters


def main():

    print()
    print("=" * 82)
    print(
        " GOLD SCALP AI V3 - PRECISION HTF DISCOVERY"
    )
    print(
        " READ ONLY"
    )
    print("=" * 82)
    print()

    if not mt5.initialize():

        raise RuntimeError(
            "MT5 init failed: "
            f"{mt5.last_error()}"
        )

    try:

        account = (
            mt5.account_info()
        )

        if account is None:
            raise RuntimeError(
                "No MT5 account."
            )

        terminal = (
            mt5.terminal_info()
        )

        if (
            terminal is None
            or not terminal.connected
        ):
            raise RuntimeError(
                "MT5 is not connected."
            )

        mt5.symbol_select(
            SYMBOL,
            True,
        )

        tick = (
            mt5.symbol_info_tick(
                SYMBOL
            )
        )

        if tick is None:
            raise RuntimeError(
                "No XAUUSD tick."
            )

        current_price = (
            float(tick.bid)
            + float(tick.ask)
        ) / 2.0

        print(
            f"Account      : ****"
            f"{str(account.login)[-4:]}"
        )

        print(
            f"Current BID  : "
            f"{tick.bid:.2f}"
        )

        print(
            f"Current ASK  : "
            f"{tick.ask:.2f}"
        )

        print(
            f"Mid          : "
            f"{current_price:.2f}"
        )

        print()

        all_zones = []

        for (
            name,
            timeframe,
            count,
            max_width_factor,
        ) in TIMEFRAMES:

            rates = (
                mt5.copy_rates_from_pos(
                    SYMBOL,
                    timeframe,
                    0,
                    count,
                )
            )

            if (
                rates is None
                or len(rates) == 0
            ):

                print(
                    f"{name}: NO DATA"
                )

                continue

            candles = (
                rates_to_candles(
                    rates
                )
            )

            zones = (
                detect_candidates(
                    name,
                    candles,
                    current_price,
                    max_width_factor,
                )
            )

            all_zones.extend(
                zones
            )

            fresh_count = sum(
                1
                for z in zones
                if z.fresh
            )

            fib_count = sum(
                1
                for z in zones
                if z.fib_confluence
            )

            print(
                f"{name:<3} "
                f"candles={len(candles):<4} "
                f"zones={len(zones):<4} "
                f"fresh={fresh_count:<4} "
                f"fib={fib_count}"
            )

        buy_zones = [
            z
            for z in all_zones
            if z.direction == "BUY"
        ]

        # Ranking is independent
        # of teacher levels.
        buy_zones.sort(
            key=lambda z: (
                -z.score,
                z.distance_from_market,
            )
        )

        print()
        print("=" * 82)
        print(
            " TOP BUY PRECISION ZONES"
        )
        print("=" * 82)

        for index, zone in enumerate(
            buy_zones[:20],
            start=1,
        ):

            print()

            print(
                f"#{index:02d} "
                f"{zone.timeframe} BUY"
            )

            print(
                f"Zone       : "
                f"{zone.low:.2f}"
                f" -> "
                f"{zone.high:.2f}"
            )

            print(
                f"Mid        : "
                f"{zone.midpoint:.2f}"
            )

            print(
                f"Width      : "
                f"${zone.width:.2f}"
            )

            print(
                "State      : "
                + (
                    "FRESH"
                    if zone.fresh
                    else (
                        "RETESTED x"
                        f"{zone.real_retests}"
                    )
                )
            )

            print(
                f"Impulse    : "
                f"{zone.displacement_score:.2f}x"
            )

            print(
                f"Fib hits   : "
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

            print(
                f"Score      : "
                f"{zone.score:.2f}"
            )

            print(
                f"Created    : "
                f"{zone.created_at:%Y-%m-%d %H:%M}"
            )

        print()
        print("=" * 82)
        print(
            " BUY CONFLUENCE CLUSTERS"
        )
        print("=" * 82)

        clusters = (
            build_clusters(
                buy_zones
            )
        )

        clusters.sort(
            key=lambda c: (
                -c.score,
                abs(
                    current_price
                    - c.midpoint
                ),
            )
        )

        for index, cluster in enumerate(
            clusters[:12],
            start=1,
        ):

            print()

            print(
                f"CLUSTER #{index:02d}"
            )

            print(
                f"Range       : "
                f"{cluster.low:.2f}"
                f" -> "
                f"{cluster.high:.2f}"
            )

            print(
                f"Mid         : "
                f"{cluster.midpoint:.2f}"
            )

            print(
                f"Members     : "
                f"{len(cluster.members)}"
            )

            print(
                f"Timeframes  : "
                f"{cluster.timeframe_count}"
            )

            print(
                f"Fresh       : "
                f"{cluster.fresh_members}"
            )

            print(
                f"Fib members : "
                f"{cluster.fib_members}"
            )

            print(
                f"Score       : "
                f"{cluster.score:.2f}"
            )

            member_text = ", ".join(
                (
                    f"{z.timeframe}:"
                    f"{z.midpoint:.2f}"
                    f"({'F' if z.fresh else 'T'})"
                )
                for z in cluster.members
            )

            print(
                f"Sources     : "
                f"{member_text}"
            )

        print()
        print("=" * 82)
        print(
            " TEACHER LEVEL COMPARISON"
        )
        print("=" * 82)

        for level in TEACHER_LEVELS:

            containing = [
                z
                for z in buy_zones
                if (
                    z.low
                    <= level
                    <= z.high
                )
            ]

            if containing:

                best = max(
                    containing,
                    key=lambda z: (
                        z.score,
                        -abs(
                            z.midpoint
                            - level
                        ),
                    ),
                )

                print()

                print(
                    f"Teacher      : "
                    f"{level:.2f}"
                )

                print(
                    "INSIDE AI ZONE: YES"
                )

                print(
                    f"AI zone      : "
                    f"{best.timeframe} "
                    f"{best.low:.2f}"
                    f" -> "
                    f"{best.high:.2f}"
                )

                print(
                    f"AI midpoint  : "
                    f"{best.midpoint:.2f}"
                )

                print(
                    "AI state     : "
                    + (
                        "FRESH"
                        if best.fresh
                        else (
                            "RETESTED x"
                            f"{best.real_retests}"
                        )
                    )
                )

                print(
                    f"AI fib       : "
                    + (
                        ", ".join(
                            f"{x:.3f}"
                            for x
                            in best.fib_hits
                        )
                        if best.fib_hits
                        else "NONE"
                    )
                )

                print(
                    f"AI score     : "
                    f"{best.score:.2f}"
                )

            else:

                nearest = min(
                    buy_zones,
                    key=lambda z: abs(
                        z.midpoint
                        - level
                    ),
                )

                distance = min(
                    abs(
                        level
                        - nearest.low
                    ),
                    abs(
                        level
                        - nearest.high
                    ),
                )

                print()

                print(
                    f"Teacher      : "
                    f"{level:.2f}"
                )

                print(
                    "INSIDE AI ZONE: NO"
                )

                print(
                    f"Nearest      : "
                    f"{nearest.timeframe} "
                    f"{nearest.low:.2f}"
                    f" -> "
                    f"{nearest.high:.2f}"
                )

                print(
                    f"Distance     : "
                    f"${distance:.2f}"
                )

        print()
        print("=" * 82)
        print(
            " V3 SAFETY"
        )
        print("=" * 82)

        print(
            "Candidate analysis only."
        )

        print(
            "Teacher levels NOT used "
            "for discovery/ranking."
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
        print("=" * 82)
        print(
            " GOLD SCALP AI V3 = COMPLETE"
        )
        print("=" * 82)

    finally:

        mt5.shutdown()


if __name__ == "__main__":
    main()
