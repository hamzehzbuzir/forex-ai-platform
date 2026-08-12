
"""
Gold Scalp AI V3.1
Local HTF Confluence + Precision-Level Discovery

READ ONLY.

Uses V3 zone discovery, then:
1. keeps only CURRENTLY relevant BUY zones,
2. prevents chain-merging,
3. builds true local-overlap clusters,
4. derives precision price anchors from zone confluence,
5. compares with teacher levels ONLY AFTER discovery.

NO order_check
NO order_send
NO database write
NO runner
NO live trading
"""

from dataclasses import dataclass, field
from typing import List

import MetaTrader5 as mt5

from scripts import gold_scalp_htf_discovery_v3 as v3


SYMBOL = "XAUUSD"

# ==========================================================
# IMPORTANT
# Comparison only.
# NOT used by discovery, clustering, scoring or ranking.
# ==========================================================

TEACHER_LEVELS = [
    4357.0,
    4353.0,
    4345.0,
]


# ==========================================================
# CURRENT-MARKET FILTERS
# ==========================================================

MAX_ZONE_WIDTH = 25.0

# Adaptive current-market search window.
# Around current XAUUSD price this is roughly $85-$90.
MAX_DISTANCE_PERCENT = 0.020

MIN_DISTANCE_WINDOW = 70.0


@dataclass
class LocalCluster:
    core_low: float
    core_high: float

    context_low: float
    context_high: float

    members: list = field(
        default_factory=list
    )

    score: float = 0.0

    @property
    def core_mid(self):
        return (
            self.core_low
            + self.core_high
        ) / 2.0

    @property
    def core_width(self):
        return (
            self.core_high
            - self.core_low
        )

    @property
    def timeframes(self):
        return sorted(
            {
                zone.timeframe
                for zone in self.members
            }
        )

    @property
    def fresh_count(self):
        return sum(
            1
            for zone in self.members
            if zone.fresh
        )

    @property
    def fib_count(self):
        return sum(
            1
            for zone in self.members
            if zone.fib_confluence
        )


@dataclass
class AnchorInput:
    price: float
    weight: float
    source: str
    timeframe: str


@dataclass
class PrecisionLevel:
    price: float
    score: float
    sources: list[str]

    cluster_low: float
    cluster_high: float

    fresh_support: int
    fib_support: int
    timeframe_support: int


def zone_distance_from_price(
    zone,
    current_price,
):
    if (
        zone.low
        <= current_price
        <= zone.high
    ):
        return 0.0

    if current_price > zone.high:
        return (
            current_price
            - zone.high
        )

    return (
        zone.low
        - current_price
    )


def current_buy_zones(
    zones,
    current_price,
):
    """
    Keep zones that are relevant to the CURRENT market.

    For BUY:
    - primarily at/below market,
    - reasonably close,
    - not extremely wide,
    - valid structure-break candidates.

    Teacher levels are NOT used here.
    """

    max_distance = max(
        MIN_DISTANCE_WINDOW,
        current_price
        * MAX_DISTANCE_PERCENT,
    )

    result = []

    for zone in zones:

        if zone.direction != "BUY":
            continue

        if not zone.broke_structure:
            continue

        if zone.width > MAX_ZONE_WIDTH:
            continue

        # We are interested in demand below/around market,
        # not distant zones far above current market.
        if (
            zone.low
            > current_price + 3.0
        ):
            continue

        distance = zone_distance_from_price(
            zone,
            current_price,
        )

        if distance > max_distance:
            continue

        result.append(
            zone
        )

    return result


def build_true_local_clusters(
    zones,
):
    """
    Critical V3.1 fix.

    V3 merged:
      A overlaps B,
      B overlaps C,
      C overlaps D
    into one huge chain.

    V3.1 requires every new member to overlap the
    COMMON CORE intersection of its cluster.

    So a cluster can never grow by chain-overlap alone.
    """

    ordered = sorted(
        zones,
        key=lambda z: (
            -z.high,
            z.low,
        ),
    )

    clusters = []

    for zone in ordered:

        best_cluster = None
        best_overlap = 0.0

        for cluster in clusters:

            overlap_low = max(
                zone.low,
                cluster.core_low,
            )

            overlap_high = min(
                zone.high,
                cluster.core_high,
            )

            overlap_size = (
                overlap_high
                - overlap_low
            )

            if overlap_size <= 0:
                continue

            if overlap_size > best_overlap:
                best_overlap = overlap_size
                best_cluster = cluster

        if best_cluster is None:

            clusters.append(
                LocalCluster(
                    core_low=zone.low,
                    core_high=zone.high,
                    context_low=zone.low,
                    context_high=zone.high,
                    members=[zone],
                )
            )

            continue

        # Intersection becomes tighter.
        best_cluster.core_low = max(
            best_cluster.core_low,
            zone.low,
        )

        best_cluster.core_high = min(
            best_cluster.core_high,
            zone.high,
        )

        # Context is only for information.
        best_cluster.context_low = min(
            best_cluster.context_low,
            zone.low,
        )

        best_cluster.context_high = max(
            best_cluster.context_high,
            zone.high,
        )

        best_cluster.members.append(
            zone
        )

    # ------------------------------------------------------
    # Score clusters without allowing one timeframe to
    # dominate just because it generated many similar zones.
    # ------------------------------------------------------

    for cluster in clusters:

        best_per_timeframe = {}

        for zone in cluster.members:

            old = best_per_timeframe.get(
                zone.timeframe
            )

            if (
                old is None
                or zone.score > old.score
            ):
                best_per_timeframe[
                    zone.timeframe
                ] = zone

        score = sum(
            min(
                zone.score,
                12.0,
            )
            for zone
            in best_per_timeframe.values()
        )

        # Multiple timeframe agreement is important.
        score += (
            len(
                best_per_timeframe
            )
            * 2.5
        )

        score += (
            min(
                cluster.fresh_count,
                3,
            )
            * 1.25
        )

        score += (
            min(
                cluster.fib_count,
                3,
            )
            * 1.00
        )

        # Tight common core is more useful for precision.
        if cluster.core_width <= 3.0:
            score += 2.0

        elif cluster.core_width <= 7.0:
            score += 1.0

        cluster.score = score

    return clusters


def anchor_inputs_for_cluster(
    cluster,
):
    """
    Generate price anchors from the discovered structure.

    NO teacher price is used.

    Candidate anchors:
    - common core top / middle / bottom,
    - member zone midpoints,
    - member zone boundaries.

    These are later merged when close together.
    """

    inputs = []

    base_weight = max(
        cluster.score,
        1.0,
    )

    # Common intersection anchors.
    inputs.append(
        AnchorInput(
            price=cluster.core_high,
            weight=base_weight * 1.20,
            source="CORE_HIGH",
            timeframe="MULTI",
        )
    )

    inputs.append(
        AnchorInput(
            price=cluster.core_mid,
            weight=base_weight * 1.15,
            source="CORE_MID",
            timeframe="MULTI",
        )
    )

    inputs.append(
        AnchorInput(
            price=cluster.core_low,
            weight=base_weight * 1.10,
            source="CORE_LOW",
            timeframe="MULTI",
        )
    )

    for zone in cluster.members:

        freshness_bonus = (
            1.20
            if zone.fresh
            else 0.85
        )

        fib_bonus = (
            1.15
            if zone.fib_confluence
            else 1.0
        )

        zone_weight = (
            max(
                zone.score,
                1.0,
            )
            * freshness_bonus
            * fib_bonus
        )

        inputs.append(
            AnchorInput(
                price=zone.midpoint,
                weight=zone_weight,
                source=(
                    "ZONE_MID"
                ),
                timeframe=zone.timeframe,
            )
        )

        inputs.append(
            AnchorInput(
                price=zone.high,
                weight=zone_weight * 0.85,
                source=(
                    "ZONE_HIGH"
                ),
                timeframe=zone.timeframe,
            )
        )

        inputs.append(
            AnchorInput(
                price=zone.low,
                weight=zone_weight * 0.75,
                source=(
                    "ZONE_LOW"
                ),
                timeframe=zone.timeframe,
            )
        )

    return inputs


def merge_anchor_inputs(
    inputs,
    tolerance=0.90,
):
    """
    Nearby anchors become one precision candidate.

    Example:
      4353.40
      4353.85
      4354.10

    can represent one local confluence level.

    $0.90 is only an experimental clustering tolerance,
    not an entry or stop-loss rule.
    """

    ordered = sorted(
        inputs,
        key=lambda x: x.price,
    )

    groups = []

    for anchor in ordered:

        matched = None

        for group in groups:

            center = (
                group["weighted_sum"]
                / group["weight"]
            )

            if abs(
                anchor.price
                - center
            ) <= tolerance:

                matched = group
                break

        if matched is None:

            groups.append(
                {
                    "weighted_sum": (
                        anchor.price
                        * anchor.weight
                    ),
                    "weight": (
                        anchor.weight
                    ),
                    "items": [
                        anchor
                    ],
                }
            )

        else:

            matched[
                "weighted_sum"
            ] += (
                anchor.price
                * anchor.weight
            )

            matched[
                "weight"
            ] += (
                anchor.weight
            )

            matched[
                "items"
            ].append(
                anchor
            )

    return groups


def precision_levels_for_cluster(
    cluster,
):
    inputs = (
        anchor_inputs_for_cluster(
            cluster
        )
    )

    groups = (
        merge_anchor_inputs(
            inputs
        )
    )

    levels = []

    for group in groups:

        price = (
            group["weighted_sum"]
            / group["weight"]
        )

        items = group[
            "items"
        ]

        timeframe_support = len(
            {
                item.timeframe
                for item in items
            }
        )

        score = (
            group["weight"]
            + timeframe_support
            * 2.0
        )

        source_strings = sorted(
            {
                (
                    f"{item.timeframe}:"
                    f"{item.source}"
                )
                for item in items
            }
        )

        levels.append(
            PrecisionLevel(
                price=price,
                score=score,
                sources=source_strings,
                cluster_low=(
                    cluster.core_low
                ),
                cluster_high=(
                    cluster.core_high
                ),
                fresh_support=(
                    cluster.fresh_count
                ),
                fib_support=(
                    cluster.fib_count
                ),
                timeframe_support=(
                    len(
                        cluster.timeframes
                    )
                ),
            )
        )

    levels.sort(
        key=lambda x: -x.score
    )

    return levels


def main():

    print()
    print("=" * 84)
    print(
        " GOLD SCALP AI V3.1 - LOCAL CONFLUENCE / PRECISION"
    )
    print(
        " READ ONLY"
    )
    print("=" * 84)
    print()

    if not mt5.initialize():

        raise RuntimeError(
            "MT5 initialize failed: "
            f"{mt5.last_error()}"
        )

    try:

        account = (
            mt5.account_info()
        )

        terminal = (
            mt5.terminal_info()
        )

        if account is None:
            raise RuntimeError(
                "No MT5 account."
            )

        if (
            terminal is None
            or not terminal.connected
        ):
            raise RuntimeError(
                "MT5 not connected."
            )

        if not mt5.symbol_select(
            SYMBOL,
            True,
        ):
            raise RuntimeError(
                "Could not select XAUUSD."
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
            f"Account       : ****"
            f"{str(account.login)[-4:]}"
        )

        print(
            f"Current BID   : "
            f"{tick.bid:.2f}"
        )

        print(
            f"Current ASK   : "
            f"{tick.ask:.2f}"
        )

        print(
            f"Mid           : "
            f"{current_price:.2f}"
        )

        print()

        all_zones = []

        for (
            name,
            timeframe,
            count,
            max_width_factor,
        ) in v3.TIMEFRAMES:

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
                v3.rates_to_candles(
                    rates
                )
            )

            zones = (
                v3.detect_candidates(
                    name,
                    candles,
                    current_price,
                    max_width_factor,
                )
            )

            all_zones.extend(
                zones
            )

            print(
                f"{name:<3} "
                f"raw_zones="
                f"{len(zones)}"
            )

        relevant = (
            current_buy_zones(
                all_zones,
                current_price,
            )
        )

        max_distance = max(
            MIN_DISTANCE_WINDOW,
            current_price
            * MAX_DISTANCE_PERCENT,
        )

        print()
        print(
            f"Current BUY search window : "
            f"${max_distance:.2f}"
        )

        print(
            f"Relevant BUY zones        : "
            f"{len(relevant)}"
        )

        clusters = (
            build_true_local_clusters(
                relevant
            )
        )

        clusters.sort(
            key=lambda c: (
                -c.score,
                abs(
                    current_price
                    - c.core_mid
                ),
            )
        )

        print()
        print("=" * 84)
        print(
            " LOCAL BUY CONFLUENCE CLUSTERS"
        )
        print("=" * 84)

        for index, cluster in enumerate(
            clusters[:10],
            start=1,
        ):

            print()

            print(
                f"CLUSTER #{index:02d}"
            )

            print(
                f"Core       : "
                f"{cluster.core_low:.2f}"
                f" -> "
                f"{cluster.core_high:.2f}"
            )

            print(
                f"Core mid   : "
                f"{cluster.core_mid:.2f}"
            )

            print(
                f"Context    : "
                f"{cluster.context_low:.2f}"
                f" -> "
                f"{cluster.context_high:.2f}"
            )

            print(
                f"Members    : "
                f"{len(cluster.members)}"
            )

            print(
                f"Timeframes : "
                + ", ".join(
                    cluster.timeframes
                )
            )

            print(
                f"Fresh      : "
                f"{cluster.fresh_count}"
            )

            print(
                f"Fib        : "
                f"{cluster.fib_count}"
            )

            print(
                f"Score      : "
                f"{cluster.score:.2f}"
            )

            members = sorted(
                cluster.members,
                key=lambda z: (
                    z.timeframe,
                    z.midpoint,
                )
            )

            for zone in members:

                print(
                    "  - "
                    f"{zone.timeframe} "
                    f"{zone.low:.2f}"
                    f" -> "
                    f"{zone.high:.2f} "
                    f"mid={zone.midpoint:.2f} "
                    + (
                        "FRESH "
                        if zone.fresh
                        else (
                            "RETEST "
                            f"x{zone.real_retests} "
                        )
                    )
                    + (
                        "FIB="
                        + ",".join(
                            f"{x:.3f}"
                            for x
                            in zone.fib_hits
                        )
                        if zone.fib_hits
                        else "FIB=NONE"
                    )
                )

        # ==================================================
        # PRECISION LEVEL DISCOVERY
        # ==================================================

        all_precision = []

        # Focus on top local clusters,
        # but teacher levels are still unknown to ranking.
        for cluster in clusters[:10]:

            levels = (
                precision_levels_for_cluster(
                    cluster
                )
            )

            all_precision.extend(
                levels[:6]
            )

        # Deduplicate across clusters.
        merged_global = []

        for level in sorted(
            all_precision,
            key=lambda x: -x.score,
        ):

            duplicate = None

            for existing in merged_global:

                if abs(
                    existing.price
                    - level.price
                ) <= 0.75:

                    duplicate = existing
                    break

            if duplicate is None:

                merged_global.append(
                    level
                )

            elif level.score > duplicate.score:

                merged_global.remove(
                    duplicate
                )

                merged_global.append(
                    level
                )

        # For current BUY scalp relevance:
        # prefer levels below/near current market.
        merged_global = [
            x
            for x in merged_global
            if (
                x.price
                <= current_price + 2.0
            )
        ]

        merged_global.sort(
            key=lambda x: (
                -x.score,
                abs(
                    current_price
                    - x.price
                ),
            )
        )

        print()
        print("=" * 84)
        print(
            " AI PRECISION BUY LEVELS"
        )
        print("=" * 84)

        for index, level in enumerate(
            merged_global[:12],
            start=1,
        ):

            print()

            print(
                f"PRECISION #{index:02d}"
            )

            print(
                f"Price       : "
                f"{level.price:.2f}"
            )

            print(
                f"Score       : "
                f"{level.score:.2f}"
            )

            print(
                f"Core zone   : "
                f"{level.cluster_low:.2f}"
                f" -> "
                f"{level.cluster_high:.2f}"
            )

            print(
                f"HTF support : "
                f"{level.timeframe_support}"
            )

            print(
                f"Fresh       : "
                f"{level.fresh_support}"
            )

            print(
                f"Fib support : "
                f"{level.fib_support}"
            )

            print(
                "Sources     : "
                + ", ".join(
                    level.sources
                )
            )

            print(
                f"Distance    : "
                f"${abs(current_price - level.price):.2f}"
            )

        # ==================================================
        # ONLY NOW compare teacher/manual levels.
        # ==================================================

        print()
        print("=" * 84)
        print(
            " TEACHER COMPARISON - AFTER DISCOVERY"
        )
        print("=" * 84)

        if not merged_global:

            print(
                "No precision levels discovered."
            )

        else:

            for teacher in TEACHER_LEVELS:

                nearest = min(
                    merged_global,
                    key=lambda x: abs(
                        x.price
                        - teacher
                    ),
                )

                difference = abs(
                    nearest.price
                    - teacher
                )

                print()

                print(
                    f"Teacher     : "
                    f"{teacher:.2f}"
                )

                print(
                    f"Nearest AI  : "
                    f"{nearest.price:.2f}"
                )

                print(
                    f"Difference  : "
                    f"${difference:.2f}"
                )

                print(
                    f"AI score    : "
                    f"{nearest.score:.2f}"
                )

                print(
                    f"AI core     : "
                    f"{nearest.cluster_low:.2f}"
                    f" -> "
                    f"{nearest.cluster_high:.2f}"
                )

        print()
        print("=" * 84)
        print(
            " V3.1 SAFETY"
        )
        print("=" * 84)

        print(
            "Teacher levels NOT used "
            "for discovery or ranking."
        )

        print(
            "Precision levels are "
            "research candidates only."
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
        print("=" * 84)
        print(
            " GOLD SCALP AI V3.1 = COMPLETE"
        )
        print("=" * 84)

    finally:

        mt5.shutdown()


if __name__ == "__main__":
    main()
