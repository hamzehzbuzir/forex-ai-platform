
"""
Gold Scalp AI V3.4
STRICT LOWER-TIMEFRAME REFINEMENT

Workflow:
HTF fresh demand
    ->
M15 / M5 refinement
    ->
micro supply/demand structure
    ->
Fib Retracement confluence
    ->
precision candidate levels

Teacher levels are used ONLY AFTER generation.

Trend-Based Fib Extension is intentionally NOT used
for entry generation in this version.

READ ONLY.
"""

from dataclasses import dataclass
from datetime import timezone
from statistics import median

import MetaTrader5 as mt5

from scripts import gold_scalp_htf_discovery_v3 as v3
from scripts import gold_scalp_snapshot_v321 as strict
from scripts import gold_scalp_fib_forensics_v33 as fib


SYMBOL = "XAUUSD"

TEACHER_LEVELS = [
    4357.0,
    4353.0,
    4345.0,
]


LTF_CONFIG = [
    (
        "M15",
        mt5.TIMEFRAME_M15,
        700,
        15 * 60,
        1.75,
        6.0,
    ),
    (
        "M5",
        mt5.TIMEFRAME_M5,
        1200,
        5 * 60,
        1.75,
        4.0,
    ),
]


MAX_PARENT_DISTANCE = 30.0
MAX_PARENT_WIDTH = 25.0


@dataclass
class RawLevel:
    price: float
    source_type: str
    timeframe: str
    source_id: str
    detail: str


def strict_rates(
    timeframe,
    count,
    seconds,
    snapshot_utc,
):
    rates = mt5.copy_rates_from(
        SYMBOL,
        timeframe,
        snapshot_utc,
        count + 50,
    )

    if rates is None:
        return []

    cutoff = int(
        snapshot_utc.timestamp()
    )

    closed = [
        row
        for row in rates
        if (
            int(row["time"])
            + seconds
            <= cutoff
        )
    ]

    if len(closed) > count:
        closed = closed[-count:]

    return closed


def overlaps(
    a_low,
    a_high,
    b_low,
    b_high,
):
    return (
        a_low <= b_high
        and a_high >= b_low
    )


def inside_parent(
    price,
    parents,
):
    return any(
        parent.low
        <= price
        <= parent.high
        for parent in parents
    )


def overlapping_parents(
    zone,
    parents,
):
    return [
        parent
        for parent in parents
        if overlaps(
            zone.low,
            zone.high,
            parent.low,
            parent.high,
        )
    ]


def get_parent_zones(
    snapshot_zones,
    snapshot_price,
):
    parents = []

    for zone in snapshot_zones:

        if zone.direction != "BUY":
            continue

        if zone.timeframe not in {
            "H1",
            "H4",
        }:
            continue

        if not zone.fresh:
            continue

        if zone.width > MAX_PARENT_WIDTH:
            continue

        if zone.high > snapshot_price + 2.0:
            continue

        distance = (
            snapshot_price
            - zone.high
        )

        if (
            distance < 0
            or distance
            > MAX_PARENT_DISTANCE
        ):
            continue

        parents.append(
            zone
        )

    parents.sort(
        key=lambda z: (
            snapshot_price - z.high,
            -z.score,
        )
    )

    return parents


def build_micro_zones(
    snapshot_utc,
    snapshot_price,
    parents,
):
    all_micro = []

    candles_map = {}

    audit = []

    for (
        name,
        timeframe,
        count,
        seconds,
        width_factor,
        absolute_width,
    ) in LTF_CONFIG:

        rates = strict_rates(
            timeframe,
            count,
            seconds,
            snapshot_utc,
        )

        if not rates:
            continue

        candles = (
            v3.rates_to_candles(
                rates
            )
        )

        candles_map[name] = (
            candles
        )

        raw_zones = (
            v3.detect_candidates(
                name,
                candles,
                snapshot_price,
                width_factor,
            )
        )

        micro = []

        for zone in raw_zones:

            if zone.direction != "BUY":
                continue

            if not zone.fresh:
                continue

            if zone.width > absolute_width:
                continue

            if not overlapping_parents(
                zone,
                parents,
            ):
                continue

            micro.append(
                zone
            )

        micro.sort(
            key=lambda z: (
                snapshot_price
                - z.high
                if z.high <= snapshot_price
                else 999999,
                -z.score,
            )
        )

        all_micro.extend(
            micro
        )

        audit.append(
            (
                name,
                len(candles),
                len(raw_zones),
                len(micro),
                candles[-1].time,
            )
        )

    return (
        all_micro,
        candles_map,
        audit,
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


def impulse_for_micro_zone(
    zone,
    candles,
):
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

    high_index_relative, candle = max(
        enumerate(after),
        key=lambda item: (
            item[1].high
        ),
    )

    b = candle.high
    a = zone.low

    if b <= a:
        return None

    return {
        "A": a,
        "B": b,
        "high_index": (
            index
            + 1
            + high_index_relative
        ),
    }


def build_raw_levels(
    micro_zones,
    candles_map,
    parents,
):
    levels = []

    for number, zone in enumerate(
        micro_zones,
        start=1,
    ):
        source_id = (
            f"{zone.timeframe}"
            f"-{zone.created_at.isoformat()}"
        )

        # --------------------------------------
        # MICRO STRUCTURAL LEVELS
        # --------------------------------------

        structural = [
            (
                zone.high,
                "ZONE_HIGH",
            ),
            (
                zone.midpoint,
                "ZONE_MID",
            ),
            (
                zone.low,
                "ZONE_LOW",
            ),
        ]

        for price, detail in structural:

            if inside_parent(
                price,
                parents,
            ):
                levels.append(
                    RawLevel(
                        price=price,
                        source_type="STRUCTURE",
                        timeframe=(
                            zone.timeframe
                        ),
                        source_id=(
                            source_id
                        ),
                        detail=detail,
                    )
                )

        # --------------------------------------
        # MICRO FIB RETRACEMENT
        # --------------------------------------

        candles = candles_map.get(
            zone.timeframe
        )

        if not candles:
            continue

        impulse = (
            impulse_for_micro_zone(
                zone,
                candles,
            )
        )

        if impulse is None:
            continue

        for ratio, price in (
            fib.fib_retracement_prices(
                impulse["A"],
                impulse["B"],
            )
        ):

            if not inside_parent(
                price,
                parents,
            ):
                continue

            levels.append(
                RawLevel(
                    price=price,
                    source_type="FIB",
                    timeframe=(
                        zone.timeframe
                    ),
                    source_id=(
                        source_id
                    ),
                    detail=(
                        f"FIB_{ratio:.3f}"
                    ),
                )
            )

    return levels


def adaptive_tolerance(
    candles_map,
):
    """
    Grouping tolerance derived from actual M5
    volatility, NOT teacher prices.
    """

    candles = candles_map.get(
        "M5",
        []
    )

    ranges = [
        candle.range
        for candle in candles[-300:]
        if candle.range > 0
    ]

    if not ranges:
        return 0.50

    typical = median(
        ranges
    )

    tolerance = (
        typical * 0.15
    )

    tolerance = max(
        0.30,
        tolerance,
    )

    tolerance = min(
        0.80,
        tolerance,
    )

    return tolerance


def cluster_levels(
    raw_levels,
    tolerance,
    snapshot_price,
):
    groups = []

    for level in sorted(
        raw_levels,
        key=lambda x: x.price,
    ):

        best = None
        best_diff = None

        for group in groups:

            center = sum(
                item.price
                for item in group
            ) / len(group)

            difference = abs(
                level.price
                - center
            )

            if (
                difference <= tolerance
                and (
                    best_diff is None
                    or difference
                    < best_diff
                )
            ):
                best = group
                best_diff = difference

        if best is None:
            groups.append(
                [level]
            )

        else:
            best.append(
                level
            )

    results = []

    for group in groups:

        price = sum(
            item.price
            for item in group
        ) / len(group)

        unique_zones = {
            item.source_id
            for item in group
        }

        timeframes = {
            item.timeframe
            for item in group
        }

        source_types = {
            item.source_type
            for item in group
        }

        fib_count = sum(
            1
            for item in group
            if item.source_type
            == "FIB"
        )

        structure_count = sum(
            1
            for item in group
            if item.source_type
            == "STRUCTURE"
        )

        support_score = (
            len(unique_zones) * 3.0
            + len(timeframes) * 2.0
            + len(source_types) * 2.0
            + min(
                fib_count,
                4,
            ) * 0.75
            + min(
                structure_count,
                4,
            ) * 0.50
        )

        distance = abs(
            snapshot_price
            - price
        )

        # Modest distance adjustment.
        relevance = (
            1.0
            / (
                1.0
                + distance / 100.0
            )
        )

        score = (
            support_score
            * relevance
        )

        results.append(
            {
                "price": price,
                "score": score,
                "distance": distance,
                "zones": len(
                    unique_zones
                ),
                "timeframes": sorted(
                    timeframes
                ),
                "types": sorted(
                    source_types
                ),
                "fib_count": fib_count,
                "structure_count": (
                    structure_count
                ),
                "items": group,
            }
        )

    results.sort(
        key=lambda x: (
            -x["score"],
            x["distance"],
        )
    )

    return results


def main():

    print()
    print("=" * 92)
    print(
        " GOLD SCALP AI V3.4 - M15/M5 HTF REFINEMENT"
    )
    print("=" * 92)

    (
        snapshot_local,
        snapshot_utc,
    ) = strict.parse_snapshot()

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

        quote = (
            strict.historical_tick(
                snapshot_utc
            )
        )

        snapshot_price = (
            quote["mid"]
        )

        print()
        print(
            "Snapshot Jordan :",
            snapshot_local.strftime(
                "%Y-%m-%d %H:%M:%S"
            ),
        )

        print(
            f"Snapshot MID    : "
            f"{snapshot_price:.2f}"
        )

        (
            snapshot_zones,
            _
        ) = strict.discover_snapshot(
            snapshot_utc,
            snapshot_price,
        )

        parents = get_parent_zones(
            snapshot_zones,
            snapshot_price,
        )

        print()
        print("=" * 92)
        print(
            " FRESH HTF PARENT DEMAND"
        )
        print("=" * 92)

        for index, zone in enumerate(
            parents,
            start=1,
        ):

            print(
                f"#{index:02d} "
                f"{zone.timeframe} "
                f"{zone.low:.2f}"
                f" -> "
                f"{zone.high:.2f} "
                f"mid={zone.midpoint:.2f} "
                f"fib="
                + (
                    ",".join(
                        f"{x:.3f}"
                        for x in zone.fib_hits
                    )
                    if zone.fib_hits
                    else "NONE"
                )
            )

        (
            micro,
            candles_map,
            audit,
        ) = build_micro_zones(
            snapshot_utc,
            snapshot_price,
            parents,
        )

        print()
        print("=" * 92)
        print(
            " LOWER-TIMEFRAME AUDIT"
        )
        print("=" * 92)

        for (
            name,
            candle_count,
            raw_count,
            fresh_count,
            last_time,
        ) in audit:

            print(
                f"{name:<3} "
                f"closed={candle_count:<4} "
                f"raw_zones={raw_count:<4} "
                f"fresh_in_HTF="
                f"{fresh_count:<3} "
                f"last_closed_open="
                f"{last_time:%m-%d %H:%M} UTC"
            )

        print()
        print("=" * 92)
        print(
            " FRESH M15 / M5 REFINEMENT ZONES"
        )
        print("=" * 92)

        for index, zone in enumerate(
            micro[:20],
            start=1,
        ):

            parents_for_zone = (
                overlapping_parents(
                    zone,
                    parents,
                )
            )

            parent_text = ", ".join(
                (
                    f"{p.timeframe}:"
                    f"{p.low:.2f}-"
                    f"{p.high:.2f}"
                )
                for p
                in parents_for_zone
            )

            print()
            print(
                f"#{index:02d} "
                f"{zone.timeframe}"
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
                f"Width     : "
                f"${zone.width:.2f}"
            )

            print(
                f"Impulse   : "
                f"{zone.displacement_score:.2f}x"
            )

            print(
                f"Created   : "
                f"{zone.created_at:%m-%d %H:%M} UTC"
            )

            print(
                f"Parent    : "
                f"{parent_text}"
            )

        raw_levels = (
            build_raw_levels(
                micro,
                candles_map,
                parents,
            )
        )

        tolerance = (
            adaptive_tolerance(
                candles_map
            )
        )

        clusters = (
            cluster_levels(
                raw_levels,
                tolerance,
                snapshot_price,
            )
        )

        print()
        print(
            f"Adaptive grouping tolerance : "
            f"${tolerance:.2f}"
        )

        print(
            f"Generated raw levels        : "
            f"{len(raw_levels)}"
        )

        print(
            f"Precision clusters          : "
            f"{len(clusters)}"
        )

        print()
        print("=" * 92)
        print(
            " AI LOWER-TIMEFRAME PRECISION LEVELS"
        )
        print("=" * 92)

        for rank, level in enumerate(
            clusters[:20],
            start=1,
        ):

            print()
            print(
                f"RANK #{rank:02d}"
            )

            print(
                f"Price       : "
                f"{level['price']:.2f}"
            )

            print(
                f"Score       : "
                f"{level['score']:.2f}"
            )

            print(
                f"Distance    : "
                f"${level['distance']:.2f}"
            )

            print(
                f"Micro zones : "
                f"{level['zones']}"
            )

            print(
                "Timeframes  : "
                + ", ".join(
                    level[
                        "timeframes"
                    ]
                )
            )

            print(
                "Sources     : "
                + ", ".join(
                    level["types"]
                )
            )

            print(
                f"Fib support : "
                f"{level['fib_count']}"
            )

            print(
                f"Structure   : "
                f"{level['structure_count']}"
            )

            details = sorted(
                {
                    (
                        f"{item.timeframe}:"
                        f"{item.detail}"
                    )
                    for item
                    in level["items"]
                }
            )

            print(
                "Details     : "
                + ", ".join(
                    details
                )
            )

        # ==================================================
        # TEACHER LEVELS ENTER ONLY NOW
        # ==================================================

        print()
        print("=" * 92)
        print(
            " TEACHER COMPARISON - AFTER LTF GENERATION"
        )
        print("=" * 92)

        for teacher in (
            TEACHER_LEVELS
        ):

            if not clusters:

                print(
                    "No refinement levels."
                )
                break

            rank, nearest = min(
                enumerate(
                    clusters,
                    start=1,
                ),
                key=lambda pair: abs(
                    pair[1]["price"]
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
                f"AI rank     : "
                f"#{rank}"
            )

            print(
                "Sources     : "
                + ", ".join(
                    nearest["types"]
                )
            )

            print(
                f"Fib support : "
                f"{nearest['fib_count']}"
            )

            print(
                f"Structure   : "
                f"{nearest['structure_count']}"
            )

        print()
        print("=" * 92)
        print(
            " V3.4 AUDIT"
        )
        print("=" * 92)

        print(
            "HTF zones discovered first."
        )

        print(
            "M15/M5 used only to refine "
            "inside HTF demand."
        )

        print(
            "Teacher levels used only "
            "after AI generation."
        )

        print(
            "Trend-Based Fib Extension "
            "NOT used for entry generation."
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
        print("=" * 92)
        print(
            " GOLD SCALP AI V3.4 = COMPLETE"
        )
        print("=" * 92)

    finally:
        mt5.shutdown()


if __name__ == "__main__":
    main()
