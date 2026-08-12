
"""
Gold Scalp AI V3.2.1
STRICT NO-LOOKAHEAD SNAPSHOT AUDIT

Fixes V3.2 historical-bar leakage:
- Snapshot price uses historical MT5 ticks <= snapshot time.
- HTF analysis uses FULLY CLOSED candles only.
- Candle that was still forming at snapshot is excluded.
- Current state also uses closed candles only.

READ ONLY.
NO trading.
"""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import os

import MetaTrader5 as mt5

from scripts import gold_scalp_htf_discovery_v3 as v3
from scripts import gold_scalp_precision_v31 as v31
from scripts import gold_scalp_snapshot_v32 as v32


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


TF_SECONDS = {
    "W1": 7 * 24 * 60 * 60,
    "D1": 24 * 60 * 60,
    "H4": 4 * 60 * 60,
    "H1": 60 * 60,
}


def parse_snapshot():

    local = datetime.strptime(
        AS_OF_TEXT,
        "%Y-%m-%d %H:%M:%S",
    ).replace(
        tzinfo=JORDAN
    )

    return (
        local,
        local.astimezone(
            timezone.utc
        ),
    )


def strict_closed_rates(
    name,
    timeframe,
    count,
    as_of_utc,
):
    """
    Only bars whose entire nominal duration
    ended before/equal snapshot are allowed.
    """

    rates = mt5.copy_rates_from(
        SYMBOL,
        timeframe,
        as_of_utc,
        count + 20,
    )

    if rates is None:
        return []

    cutoff = int(
        as_of_utc.timestamp()
    )

    seconds = TF_SECONDS[name]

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


def current_closed_rates(
    timeframe,
    count,
):
    """
    Shift 1 = skip current forming MT5 candle.
    """

    rates = mt5.copy_rates_from_pos(
        SYMBOL,
        timeframe,
        1,
        count,
    )

    if rates is None:
        return []

    return list(rates)


def historical_tick(
    as_of_utc,
):
    """
    Exact historical market quote at/before snapshot.
    """

    start = (
        as_of_utc
        - timedelta(minutes=10)
    )

    ticks = mt5.copy_ticks_range(
        SYMBOL,
        start,
        as_of_utc,
        mt5.COPY_TICKS_ALL,
    )

    if (
        ticks is not None
        and len(ticks) > 0
    ):

        cutoff_ms = int(
            as_of_utc.timestamp()
            * 1000
        )

        eligible = [
            tick
            for tick in ticks
            if int(
                tick["time_msc"]
            ) <= cutoff_ms
        ]

        if eligible:

            tick = eligible[-1]

            bid = float(
                tick["bid"]
            )

            ask = float(
                tick["ask"]
            )

            if bid > 0 and ask > 0:

                return {
                    "bid": bid,
                    "ask": ask,
                    "mid": (
                        bid + ask
                    ) / 2.0,
                    "time": datetime.fromtimestamp(
                        int(
                            tick["time"]
                        ),
                        tz=timezone.utc,
                    ),
                    "source": "HISTORICAL_TICK",
                }

    # Safe fallback:
    # use last FULLY CLOSED M1 candle.
    rates = mt5.copy_rates_from(
        SYMBOL,
        mt5.TIMEFRAME_M1,
        as_of_utc,
        10,
    )

    if (
        rates is None
        or len(rates) == 0
    ):
        raise RuntimeError(
            "No historical tick/M1 data."
        )

    cutoff = int(
        as_of_utc.timestamp()
    )

    eligible = [
        row
        for row in rates
        if (
            int(row["time"])
            + 60
            <= cutoff
        )
    ]

    if not eligible:
        raise RuntimeError(
            "No fully closed M1 candle."
        )

    row = eligible[-1]

    price = float(
        row["close"]
    )

    return {
        "bid": price,
        "ask": price,
        "mid": price,
        "time": datetime.fromtimestamp(
            int(row["time"]) + 60,
            tz=timezone.utc,
        ),
        "source": "CLOSED_M1_FALLBACK",
    }


def discover_snapshot(
    as_of_utc,
    reference_price,
):

    all_zones = []

    audit = []

    for (
        name,
        timeframe,
        count,
        max_width_factor,
    ) in v3.TIMEFRAMES:

        rates = strict_closed_rates(
            name,
            timeframe,
            count,
            as_of_utc,
        )

        if not rates:
            continue

        candles = v3.rates_to_candles(
            rates
        )

        zones = v3.detect_candidates(
            name,
            candles,
            reference_price,
            max_width_factor,
        )

        all_zones.extend(
            zones
        )

        last = candles[-1]

        audit.append(
            (
                name,
                len(candles),
                last.time,
                len(zones),
            )
        )

    return (
        all_zones,
        audit,
    )


def discover_current_closed(
    reference_price,
):

    all_zones = []

    for (
        name,
        timeframe,
        count,
        max_width_factor,
    ) in v3.TIMEFRAMES:

        rates = current_closed_rates(
            timeframe,
            count,
        )

        if not rates:
            continue

        candles = v3.rates_to_candles(
            rates
        )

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


def current_match(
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


def main():

    print()
    print("=" * 88)
    print(
        " GOLD SCALP AI V3.2.1 - STRICT NO LOOKAHEAD"
    )
    print("=" * 88)

    local_time, as_of_utc = (
        parse_snapshot()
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
            "MT5 init failed: "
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

        quote = historical_tick(
            as_of_utc
        )

        snapshot_price = (
            quote["mid"]
        )

        print()
        print(
            f"Snapshot BID   : "
            f"{quote['bid']:.2f}"
        )

        print(
            f"Snapshot ASK   : "
            f"{quote['ask']:.2f}"
        )

        print(
            f"Snapshot MID   : "
            f"{snapshot_price:.2f}"
        )

        print(
            "Quote source   :",
            quote["source"],
        )

        print(
            "Quote UTC      :",
            quote["time"].strftime(
                "%Y-%m-%d %H:%M:%S"
            ),
        )

        (
            snapshot_zones,
            audit,
        ) = discover_snapshot(
            as_of_utc,
            snapshot_price,
        )

        tick_now = (
            mt5.symbol_info_tick(
                SYMBOL
            )
        )

        current_reference = (
            (
                float(tick_now.bid)
                + float(tick_now.ask)
            )
            / 2.0
        )

        current_zones = (
            discover_current_closed(
                current_reference
            )
        )

        print()
        print("=" * 88)
        print(
            " CLOSED-CANDLE AUDIT"
        )
        print("=" * 88)

        for (
            name,
            count,
            last_time,
            zones,
        ) in audit:

            print(
                f"{name:<3} "
                f"candles={count:<4} "
                f"last_closed_open="
                f"{last_time:%Y-%m-%d %H:%M} UTC "
                f"zones={zones}"
            )

        relevant = (
            v31.current_buy_zones(
                snapshot_zones,
                snapshot_price,
            )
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
        print(
            f"Snapshot zones : "
            f"{len(snapshot_zones)}"
        )

        print(
            f"Relevant BUY   : "
            f"{len(relevant)}"
        )

        print()
        print("=" * 88)
        print(
            " STRICT SNAPSHOT BUY CLUSTERS"
        )
        print("=" * 88)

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
                "Timeframes  : "
                + ", ".join(
                    cluster.timeframes
                )
            )

            print(
                f"Fresh CALL  : "
                f"{cluster.fresh_count}"
            )

            print(
                f"Fib CALL    : "
                f"{cluster.fib_count}"
            )

            for zone in cluster.members:

                current = current_match(
                    zone,
                    current_zones,
                )

                at_call = (
                    "FRESH"
                    if zone.fresh
                    else (
                        "RETEST x"
                        f"{zone.real_retests}"
                    )
                )

                if current is None:

                    now = "NOT_FOUND"

                else:

                    now = (
                        "FRESH"
                        if current.fresh
                        else (
                            "RETEST x"
                            f"{current.real_retests}"
                        )
                    )

                fib = (
                    ",".join(
                        f"{x:.3f}"
                        for x
                        in zone.fib_hits
                    )
                    if zone.fib_hits
                    else "NONE"
                )

                print(
                    "  - "
                    f"{zone.timeframe} "
                    f"{zone.low:.2f}"
                    f" -> "
                    f"{zone.high:.2f} "
                    f"CREATED="
                    f"{zone.created_at:%m-%d %H:%M} "
                    f"AT_CALL={at_call} "
                    f"NOW={now} "
                    f"FIB={fib}"
                )

        # Use existing V3.2 ranking,
        # but on STRICT data only.
        anchors = v32.build_anchors(
            clusters,
            snapshot_price,
        )

        groups = v32.merge_anchors(
            anchors
        )

        levels = v32.rank_levels(
            groups,
            snapshot_price,
        )

        print()
        print("=" * 88)
        print(
            " STRICT AI BUY LEVELS"
        )
        print("=" * 88)

        for rank, level in enumerate(
            levels[:25],
            start=1,
        ):

            print(
                f"#{rank:02d} "
                f"price={level['price']:.2f} "
                f"dist=${level['distance']:.2f} "
                f"score="
                f"{level['actionable_score']:.2f} "
                f"fresh="
                f"{level['fresh_support']} "
                f"fib="
                f"{level['fib_support']} "
                f"tf="
                + (
                    ",".join(
                        level[
                            "timeframes"
                        ]
                    )
                    if level[
                        "timeframes"
                    ]
                    else "MULTI"
                )
            )

        print()
        print("=" * 88)
        print(
            " TEACHER COMPARISON - STRICT SNAPSHOT"
        )
        print("=" * 88)

        if not levels:

            print(
                "No AI levels."
            )

        else:

            for teacher in (
                TEACHER_LEVELS
            ):

                rank, nearest = min(
                    enumerate(
                        levels,
                        start=1,
                    ),
                    key=lambda item: abs(
                        item[1]["price"]
                        - teacher
                    ),
                )

                print()
                print(
                    f"Teacher    : "
                    f"{teacher:.2f}"
                )

                print(
                    f"Nearest AI : "
                    f"{nearest['price']:.2f}"
                )

                print(
                    f"Difference : "
                    f"${abs(nearest['price'] - teacher):.2f}"
                )

                print(
                    f"AI rank    : "
                    f"#{rank}"
                )

                print(
                    f"Fresh sup. : "
                    f"{nearest['fresh_support']}"
                )

                print(
                    f"Fib sup.   : "
                    f"{nearest['fib_support']}"
                )

        print()
        print("=" * 88)
        print(
            " SAFETY / AUDIT"
        )
        print("=" * 88)

        print(
            "FORMING HTF CANDLES EXCLUDED."
        )

        print(
            "SNAPSHOT PRICE FROM HISTORICAL "
            "TICK WHEN AVAILABLE."
        )

        print(
            "TEACHER LEVELS USED ONLY "
            "AFTER DISCOVERY/RANKING."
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
        print("=" * 88)
        print(
            " GOLD SCALP AI V3.2.1 = COMPLETE"
        )
        print("=" * 88)

    finally:

        mt5.shutdown()


if __name__ == "__main__":
    main()
