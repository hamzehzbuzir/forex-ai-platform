
"""
Gold Scalp AI V3.2

NO-LOOKAHEAD historical snapshot validation.

Goals:
- Reconstruct XAUUSD exactly as it looked at analysis time.
- Discover zones using ONLY candles available at that time.
- Determine FRESH/RETESTED state at analysis time.
- Compare with current state separately.
- Prefer BUY proximal boundaries for demand-zone execution research.
- Rank precision levels BEFORE teacher comparison.

READ ONLY.

NO order_check
NO order_send
NO database write
NO runner
NO live trading
"""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import os

import MetaTrader5 as mt5

from scripts import gold_scalp_htf_discovery_v3 as v3
from scripts import gold_scalp_precision_v31 as v31


SYMBOL = "XAUUSD"

JORDAN = ZoneInfo("Asia/Amman")

AS_OF_TEXT = os.getenv(
    "GOLD_AS_OF_JORDAN",
    "2026-08-11 13:23:00",
)

TEACHER_LEVELS = [
    4357.0,
    4353.0,
    4345.0,
]

# Comparison only.
# These levels NEVER participate in discovery/ranking.

TF_WEIGHT = {
    "W1": 1.40,
    "D1": 1.30,
    "H4": 1.20,
    "H1": 1.00,
}

ANCHOR_TOLERANCE = 0.90


def parse_as_of():
    naive = datetime.strptime(
        AS_OF_TEXT,
        "%Y-%m-%d %H:%M:%S",
    )

    local = naive.replace(
        tzinfo=JORDAN,
    )

    return (
        local,
        local.astimezone(
            timezone.utc
        ),
    )


def rates_as_of(
    timeframe,
    count,
    as_of_utc,
):
    rates = mt5.copy_rates_from(
        SYMBOL,
        timeframe,
        as_of_utc,
        count,
    )

    if rates is None:
        return []

    # Extra protection:
    # explicitly remove any candle whose open
    # is later than the requested snapshot.
    cutoff = int(
        as_of_utc.timestamp()
    )

    return [
        row
        for row in rates
        if int(row["time"]) <= cutoff
    ]


def market_price_as_of(
    as_of_utc,
):
    rates = mt5.copy_rates_from(
        SYMBOL,
        mt5.TIMEFRAME_M1,
        as_of_utc,
        5,
    )

    if rates is None or len(rates) == 0:
        raise RuntimeError(
            "Could not obtain historical M1 price."
        )

    cutoff = int(
        as_of_utc.timestamp()
    )

    eligible = [
        row
        for row in rates
        if int(row["time"]) <= cutoff
    ]

    if not eligible:
        raise RuntimeError(
            "No eligible M1 candle at snapshot."
        )

    row = eligible[-1]

    return (
        float(row["close"]),
        datetime.fromtimestamp(
            int(row["time"]),
            tz=timezone.utc,
        ),
    )


def discover(
    as_of_utc=None,
):
    all_zones = []

    for (
        name,
        timeframe,
        count,
        max_width_factor,
    ) in v3.TIMEFRAMES:

        if as_of_utc is None:
            rates = mt5.copy_rates_from_pos(
                SYMBOL,
                timeframe,
                0,
                count,
            )

        else:
            rates = rates_as_of(
                timeframe,
                count,
                as_of_utc,
            )

        if (
            rates is None
            or len(rates) == 0
        ):
            continue

        candles = v3.rates_to_candles(
            rates
        )

        # Price is irrelevant to zone construction
        # except the stored distance field.
        reference_price = candles[-1].close

        zones = v3.detect_candidates(
            name,
            candles,
            reference_price,
            max_width_factor,
        )

        all_zones.extend(
            zones
        )

    return all_zones


def match_current_zone(
    snapshot_zone,
    current_zones,
):
    matches = [
        z
        for z in current_zones
        if (
            z.direction
            == snapshot_zone.direction
            and z.timeframe
            == snapshot_zone.timeframe
            and z.created_at
            == snapshot_zone.created_at
        )
    ]

    if not matches:
        return None

    return min(
        matches,
        key=lambda z: abs(
            z.midpoint
            - snapshot_zone.midpoint
        ),
    )


def build_anchors(
    clusters,
    snapshot_price,
):
    """
    BUY-demand execution research.

    Important:
    For a demand zone approached from above,
    the HIGH/proximal boundary is encountered first.

    Therefore V3.2 gives it more execution weight
    than the distal/low boundary.

    This is still a research heuristic,
    not a confirmed teacher rule.
    """

    anchors = []

    for cluster_index, cluster in enumerate(
        clusters,
        start=1,
    ):

        # Local common area.
        anchors.append(
            {
                "price": cluster.core_high,
                "weight": (
                    cluster.score
                    * 1.25
                ),
                "source": (
                    f"C{cluster_index}:CORE_HIGH"
                ),
                "timeframe": "MULTI",
                "fresh": (
                    cluster.fresh_count
                ),
                "fib": (
                    cluster.fib_count
                ),
                "cluster": cluster,
            }
        )

        anchors.append(
            {
                "price": cluster.core_mid,
                "weight": (
                    cluster.score
                    * 0.85
                ),
                "source": (
                    f"C{cluster_index}:CORE_MID"
                ),
                "timeframe": "MULTI",
                "fresh": (
                    cluster.fresh_count
                ),
                "fib": (
                    cluster.fib_count
                ),
                "cluster": cluster,
            }
        )

        for zone in cluster.members:

            tf_weight = TF_WEIGHT.get(
                zone.timeframe,
                1.0,
            )

            freshness = (
                1.25
                if zone.fresh
                else 0.80
            )

            fib_bonus = (
                1.12
                if zone.fib_confluence
                else 1.0
            )

            base = (
                max(zone.score, 1.0)
                * tf_weight
                * freshness
                * fib_bonus
            )

            # BUY PROXIMAL EDGE:
            # the upper edge of demand.
            anchors.append(
                {
                    "price": zone.high,
                    "weight": base * 1.40,
                    "source": (
                        f"{zone.timeframe}:PROXIMAL_HIGH"
                    ),
                    "timeframe": zone.timeframe,
                    "fresh": int(zone.fresh),
                    "fib": int(
                        zone.fib_confluence
                    ),
                    "cluster": cluster,
                }
            )

            anchors.append(
                {
                    "price": zone.midpoint,
                    "weight": base * 0.85,
                    "source": (
                        f"{zone.timeframe}:MID"
                    ),
                    "timeframe": zone.timeframe,
                    "fresh": int(zone.fresh),
                    "fib": int(
                        zone.fib_confluence
                    ),
                    "cluster": cluster,
                }
            )

            anchors.append(
                {
                    "price": zone.low,
                    "weight": base * 0.50,
                    "source": (
                        f"{zone.timeframe}:DISTAL_LOW"
                    ),
                    "timeframe": zone.timeframe,
                    "fresh": int(zone.fresh),
                    "fib": int(
                        zone.fib_confluence
                    ),
                    "cluster": cluster,
                }
            )

    # No teacher-price filtering.
    # Keep only current relevant BUY levels.
    max_window = max(
        v31.MIN_DISTANCE_WINDOW,
        snapshot_price
        * v31.MAX_DISTANCE_PERCENT,
    )

    anchors = [
        a
        for a in anchors
        if (
            a["price"]
            <= snapshot_price + 3.0
            and abs(
                snapshot_price
                - a["price"]
            ) <= max_window
        )
    ]

    return anchors


def merge_anchors(
    anchors,
):
    ordered = sorted(
        anchors,
        key=lambda x: x["price"],
    )

    groups = []

    for anchor in ordered:

        best = None
        best_difference = None

        for group in groups:

            center = (
                group["weighted_sum"]
                / group["weight"]
            )

            difference = abs(
                anchor["price"]
                - center
            )

            if (
                difference
                <= ANCHOR_TOLERANCE
            ):
                if (
                    best_difference is None
                    or difference
                    < best_difference
                ):
                    best = group
                    best_difference = (
                        difference
                    )

        if best is None:

            groups.append(
                {
                    "weighted_sum": (
                        anchor["price"]
                        * anchor["weight"]
                    ),
                    "weight": anchor[
                        "weight"
                    ],
                    "items": [
                        anchor
                    ],
                }
            )

        else:

            best[
                "weighted_sum"
            ] += (
                anchor["price"]
                * anchor["weight"]
            )

            best[
                "weight"
            ] += anchor["weight"]

            best["items"].append(
                anchor
            )

    return groups


def rank_levels(
    groups,
    snapshot_price,
):
    levels = []

    for group in groups:

        price = (
            group["weighted_sum"]
            / group["weight"]
        )

        distance = max(
            0.0,
            snapshot_price - price,
        )

        structural_score = (
            group["weight"]
        )

        timeframes = {
            item["timeframe"]
            for item in group["items"]
            if item["timeframe"]
            != "MULTI"
        }

        fresh_support = sum(
            item["fresh"]
            for item in group["items"]
        )

        fib_support = sum(
            item["fib"]
            for item in group["items"]
        )

        # Distance matters, but only moderately:
        # teacher levels can legitimately sit below
        # current market and wait for future arrival.
        relevance_factor = (
            1.0
            / (
                1.0
                + distance / 120.0
            )
        )

        actionable_score = (
            structural_score
            * relevance_factor
            + len(timeframes) * 2.0
            + min(
                fresh_support,
                4,
            ) * 0.75
            + min(
                fib_support,
                3,
            ) * 0.50
        )

        sources = sorted(
            {
                item["source"]
                for item
                in group["items"]
            }
        )

        clusters = {
            id(item["cluster"]):
            item["cluster"]
            for item
            in group["items"]
        }

        levels.append(
            {
                "price": price,
                "distance": distance,
                "structural_score": (
                    structural_score
                ),
                "actionable_score": (
                    actionable_score
                ),
                "timeframes": sorted(
                    timeframes
                ),
                "fresh_support": (
                    fresh_support
                ),
                "fib_support": (
                    fib_support
                ),
                "sources": sources,
                "clusters": list(
                    clusters.values()
                ),
            }
        )

    levels.sort(
        key=lambda x: (
            -x["actionable_score"],
            x["distance"],
        )
    )

    return levels


def main():

    print()
    print("=" * 86)
    print(
        " GOLD SCALP AI V3.2 - NO LOOKAHEAD SNAPSHOT"
    )
    print("=" * 86)

    local_time, as_of_utc = (
        parse_as_of()
    )

    print()
    print(
        "Snapshot Jordan :",
        local_time.strftime(
            "%Y-%m-%d %H:%M:%S"
        ),
    )

    print(
        "Snapshot UTC    :",
        as_of_utc.strftime(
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
                "Could not select XAUUSD."
            )

        snapshot_price, price_time = (
            market_price_as_of(
                as_of_utc
            )
        )

        print()
        print(
            f"Snapshot price  : "
            f"{snapshot_price:.2f}"
        )

        print(
            "Price candle UTC:",
            price_time.strftime(
                "%Y-%m-%d %H:%M"
            ),
        )

        # ----------------------------------------------
        # NO LOOKAHEAD DATASET
        # ----------------------------------------------

        snapshot_zones = discover(
            as_of_utc
        )

        # Current dataset only for later state comparison.
        current_zones = discover(
            None
        )

        relevant = (
            v31.current_buy_zones(
                snapshot_zones,
                snapshot_price,
            )
        )

        print()
        print(
            "Snapshot zones   :",
            len(snapshot_zones),
        )

        print(
            "Relevant BUY     :",
            len(relevant),
        )

        clusters = (
            v31.build_true_local_clusters(
                relevant
            )
        )

        clusters.sort(
            key=lambda c: (
                -c.score,
                abs(
                    snapshot_price
                    - c.core_mid
                ),
            )
        )

        print()
        print("=" * 86)
        print(
            " SNAPSHOT LOCAL BUY CLUSTERS"
        )
        print("=" * 86)

        for idx, cluster in enumerate(
            clusters[:8],
            start=1,
        ):

            print()
            print(
                f"CLUSTER #{idx:02d}"
            )

            print(
                f"Core        : "
                f"{cluster.core_low:.2f}"
                f" -> "
                f"{cluster.core_high:.2f}"
            )

            print(
                f"Context     : "
                f"{cluster.context_low:.2f}"
                f" -> "
                f"{cluster.context_high:.2f}"
            )

            print(
                f"Timeframes  : "
                + ", ".join(
                    cluster.timeframes
                )
            )

            print(
                f"Members     : "
                f"{len(cluster.members)}"
            )

            print(
                f"Fresh AT CALL: "
                f"{cluster.fresh_count}"
            )

            print(
                f"Fib AT CALL  : "
                f"{cluster.fib_count}"
            )

            print(
                f"Score        : "
                f"{cluster.score:.2f}"
            )

            for zone in cluster.members:

                current = (
                    match_current_zone(
                        zone,
                        current_zones,
                    )
                )

                now_state = (
                    "NOT FOUND"
                    if current is None
                    else (
                        "FRESH"
                        if current.fresh
                        else (
                            "RETEST x"
                            f"{current.real_retests}"
                        )
                    )
                )

                print(
                    "  - "
                    f"{zone.timeframe} "
                    f"{zone.low:.2f}"
                    f" -> "
                    f"{zone.high:.2f} "
                    f"AT_CALL="
                    + (
                        "FRESH"
                        if zone.fresh
                        else (
                            "RETEST x"
                            f"{zone.real_retests}"
                        )
                    )
                    + " "
                    f"NOW={now_state} "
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

        anchors = build_anchors(
            clusters,
            snapshot_price,
        )

        groups = merge_anchors(
            anchors
        )

        levels = rank_levels(
            groups,
            snapshot_price,
        )

        print()
        print("=" * 86)
        print(
            " AI ACTIONABLE BUY LEVELS AT SNAPSHOT"
        )
        print("=" * 86)

        for rank, level in enumerate(
            levels[:15],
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
                f"Distance    : "
                f"${level['distance']:.2f}"
            )

            print(
                f"Actionable  : "
                f"{level['actionable_score']:.2f}"
            )

            print(
                f"Structural  : "
                f"{level['structural_score']:.2f}"
            )

            print(
                "Timeframes  : "
                + (
                    ", ".join(
                        level["timeframes"]
                    )
                    if level["timeframes"]
                    else "MULTI"
                )
            )

            print(
                f"Fresh sup.  : "
                f"{level['fresh_support']}"
            )

            print(
                f"Fib sup.    : "
                f"{level['fib_support']}"
            )

            print(
                "Sources     : "
                + ", ".join(
                    level["sources"]
                )
            )

        # ==================================================
        # TEACHER LEVELS ENTER ONLY HERE.
        # ==================================================

        print()
        print("=" * 86)
        print(
            " TEACHER COMPARISON - AFTER NO-LOOKAHEAD DISCOVERY"
        )
        print("=" * 86)

        for teacher in TEACHER_LEVELS:

            nearest_rank, nearest = min(
                enumerate(
                    levels,
                    start=1,
                ),
                key=lambda pair: abs(
                    pair[1]["price"]
                    - teacher
                ),
            )

            difference = abs(
                nearest["price"]
                - teacher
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
                f"${difference:.2f}"
            )

            print(
                f"AI rank     : "
                f"#{nearest_rank}"
            )

            print(
                f"Actionable  : "
                f"{nearest['actionable_score']:.2f}"
            )

            print(
                "Timeframes  : "
                + (
                    ", ".join(
                        nearest[
                            "timeframes"
                        ]
                    )
                    if nearest[
                        "timeframes"
                    ]
                    else "MULTI"
                )
            )

        print()
        print("=" * 86)
        print(
            " VALIDATION NOTES"
        )
        print("=" * 86)

        print(
            "NO LOOKAHEAD DATA USED "
            "FOR SNAPSHOT DISCOVERY."
        )

        print(
            "Teacher levels entered ONLY "
            "after AI ranking was complete."
        )

        print(
            "Fib logic remains EXPERIMENTAL "
            "until exact drawing rules are formalized."
        )

        print(
            "BUY proximal-edge weighting is "
            "a research heuristic, not yet a "
            "confirmed teacher rule."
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
        print("=" * 86)
        print(
            " GOLD SCALP AI V3.2 = COMPLETE"
        )
        print("=" * 86)

    finally:

        mt5.shutdown()


if __name__ == "__main__":
    main()
