from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass
from statistics import median
from typing import Any

SUPPORTED_STRATEGIES = {
    "ema_trend_following",
    "macd_momentum",
    "rsi_bollinger_mean_reversion",
    "support_resistance_rejection",
    "volatility_squeeze_breakout",
    "adaptive_multi_timeframe_breakout",
    "gold_scalp_video_strategy",
}


BREAKOUT_STRATEGIES = {
    "volatility_squeeze_breakout",
    "adaptive_multi_timeframe_breakout",
}


MEAN_REVERSION_STRATEGIES = {
    "rsi_bollinger_mean_reversion",
}


SUPPORT_RESISTANCE_STRATEGIES = {
    "support_resistance_rejection",
}


TREND_MOMENTUM_STRATEGIES = {
    "ema_trend_following",
    "macd_momentum",
}


GOLD_SCALP_STRATEGIES = {
    "gold_scalp_video_strategy",
}

# The original product rule (30 XAU pips = a flat $3.00 stop) was tested
# against 8,000 real M5 candles on 2026-08-21 and lost money at scale
# (PF 0.90, -10.65% return, 785 trades) - it doesn't track gold's actual
# volatility, so as gold's price/typical range grows, $3 becomes a
# tighter and tighter stop, getting shaken out by ordinary noise. A
# stop sized off the market's own recent range (same `_median_range()`
# already computed below for the spread-sanity check) tested clearly
# better: 2x that range gave PF 1.16 / +9.78% / drawdown 5.21% vs the
# fixed rule's 13.55% - see backend/scripts/backtest_gold_scalp_fixed_stop.py.
GOLD_SCALP_STOP_RANGE_MULT = 2.00
GOLD_SCALP_MIN_STOP_DISTANCE = 2.00
GOLD_SCALP_RISK_REWARD = 2.00


# How far the structural stop may sit from entry, as a multiple of the
# recent median candle range, before the setup is rejected outright
# (STOP_TOO_FAR_WAIT_OR_REJECT). This is the single most selective gate
# in this module: on 2026-09-02 it was rejecting 32-85% of every
# strategy's raw signals, and because only setups whose structure sits
# very close to entry survive it, it systematically selects for the
# tightest possible stops - which is why both real live trades that day
# were stopped out inside two minutes on 1.65 and 2.78 pip stops.
#
# Tuned per strategy, not globally, on real backtests across 6 symbols
# (see backend/scripts/backtest_precision_sl_tp.py, which reproduces this
# module's exact live behaviour - normal backtests never exercise it,
# since BacktestEngine takes generate_signal()'s own SL/TP verbatim):
#
#   rsi_bollinger_mean_reversion  1.75 -> PF 1.332 / 490 trades
#                                 3.00 -> PF 1.372 / 524 trades  <- better on both
#   macd_momentum                 1.75 -> PF 1.269 /  96 trades  <- keep
#                                 3.00 -> PF 1.049 / 252 trades  (extra trades are net losers)
#
# So a single global value is wrong: 3.00 helps mean reversion and
# breaks momentum. Anything not listed keeps the original 1.75.
DEFAULT_MAX_STOP_MEDIAN_RANGE = 1.75

STRATEGY_MAX_STOP_MEDIAN_RANGE = {
    "rsi_bollinger_mean_reversion": 3.00,
}


@dataclass(
    frozen=True,
    slots=True,
)
class PrecisionSLTPPlan:

    accepted: bool
    reason: str

    strategy: str
    direction: str

    entry: float

    stop_loss: float | None = None
    take_profit: float | None = None

    risk_reward: float | None = None

    invalidation: float | None = None

    target_basis: str | None = None
    trap_state: str = "CLEAR"

    entry_quality: str | None = None

    stop_distance: float | None = None
    target_distance: float | None = None

    safety_buffer: float | None = None

    median_candle_range: float | None = None


def _value(
    candle: Any,
    field: str,
) -> float:

    if isinstance(
        candle,
        dict,
    ):
        return float(
            candle[
                field
            ]
        )

    return float(
        getattr(
            candle,
            field,
        )
    )


def _normalize_direction(
    direction: str,
) -> str:

    value = (
        str(
            direction
        )
        .strip()
        .lower()
    )

    if value in {
        "long",
        "buy",
    }:
        return "long"

    if value in {
        "short",
        "sell",
    }:
        return "short"

    raise ValueError(
        "Direction must be long/buy or short/sell."
    )


def _median_range(
    candles: list[Any],
) -> float:

    ranges: list[float] = []

    for candle in candles[-40:]:

        value = max(
            0.0,
            (
                _value(
                    candle,
                    "high",
                )
                -
                _value(
                    candle,
                    "low",
                )
            ),
        )

        if value > 0.0:
            ranges.append(
                value
            )

    if not ranges:
        return 0.0

    return float(
        median(
            ranges
        )
    )


def _pivot_prices(
    candles: list[Any],
    *,
    field: str,
    strength: int = 2,
) -> list[
    tuple[
        int,
        float,
    ]
]:

    if field not in {
        "high",
        "low",
    }:
        raise ValueError(
            "Pivot field must be high or low."
        )

    values = [
        _value(
            candle,
            field,
        )
        for candle
        in candles
    ]

    output: list[
        tuple[
            int,
            float,
        ]
    ] = []

    for index in range(
        strength,
        len(
            values
        )
        - strength,
    ):

        current = (
            values[
                index
            ]
        )

        window = (
            values[
                index
                - strength:
                index
                + strength
                + 1
            ]
        )

        if field == "low":

            if (
                current
                == min(
                    window
                )
            ):

                output.append(
                    (
                        index,
                        current,
                    )
                )

        else:

            if (
                current
                == max(
                    window
                )
            ):

                output.append(
                    (
                        index,
                        current,
                    )
                )

    return output


def _latest_pivot_below(
    candles: list[Any],
    entry: float,
) -> float | None:

    candidates = [
        price
        for _,
        price
        in _pivot_prices(
            candles,
            field="low",
        )
        if price < entry
    ]

    if not candidates:
        return None

    return candidates[-1]


def _latest_pivot_above(
    candles: list[Any],
    entry: float,
) -> float | None:

    candidates = [
        price
        for _,
        price
        in _pivot_prices(
            candles,
            field="high",
        )
        if price > entry
    ]

    if not candidates:
        return None

    return candidates[-1]


def _nearest_structure_above(
    primary: list[Any],
    context: list[Any],
    entry: float,
) -> float | None:

    candidates: list[float] = []

    for candles in (
        primary,
        context,
    ):

        candidates.extend(
            price
            for _,
            price
            in _pivot_prices(
                candles,
                field="high",
            )
            if price > entry
        )

    if not candidates:
        return None

    return min(
        candidates
    )


def _nearest_structure_below(
    primary: list[Any],
    context: list[Any],
    entry: float,
) -> float | None:

    candidates: list[float] = []

    for candles in (
        primary,
        context,
    ):

        candidates.extend(
            price
            for _,
            price
            in _pivot_prices(
                candles,
                field="low",
            )
            if price < entry
        )

    if not candidates:
        return None

    return max(
        candidates
    )


def detect_liquidity_sweep(
    *,
    candles: Iterable[Any],
    direction: str,
) -> bool:

    candles = list(
        candles
    )

    direction = (
        _normalize_direction(
            direction
        )
    )

    if len(
        candles
    ) < 20:

        return False


    base = (
        candles[
            -20:-4
        ]
    )

    recent = (
        candles[
            -4:
        ]
    )


    if direction == "long":

        support = min(
            _value(
                candle,
                "low",
            )
            for candle
            in base
        )

        return any(
            (
                _value(
                    candle,
                    "low",
                )
                < support
            )
            and
            (
                _value(
                    candle,
                    "close",
                )
                > support
            )
            for candle
            in recent
        )


    resistance = max(
        _value(
            candle,
            "high",
        )
        for candle
        in base
    )

    return any(
        (
            _value(
                candle,
                "high",
            )
            > resistance
        )
        and
        (
            _value(
                candle,
                "close",
            )
            < resistance
        )
        for candle
        in recent
    )


def _entry_quality(
    stop_range_ratio: float,
) -> str:

    if stop_range_ratio <= 0.75:
        return "A"

    if stop_range_ratio <= 1.25:
        return "B"

    return "C"


def _reject(
    *,
    reason: str,
    strategy: str,
    direction: str,
    entry: float,
    invalidation: float | None = None,
    target_basis: str | None = None,
    trap_state: str = "CLEAR",
    stop_distance: float | None = None,
    target_distance: float | None = None,
    safety_buffer: float | None = None,
    median_candle_range: float | None = None,
) -> PrecisionSLTPPlan:

    return PrecisionSLTPPlan(
        accepted=False,
        reason=reason,
        strategy=strategy,
        direction=direction,
        entry=entry,
        invalidation=invalidation,
        target_basis=target_basis,
        trap_state=trap_state,
        stop_distance=stop_distance,
        target_distance=target_distance,
        safety_buffer=safety_buffer,
        median_candle_range=(
            median_candle_range
        ),
    )


def uses_precision_plan(strategy: str) -> bool:
    return str(strategy).strip().lower() in SUPPORTED_STRATEGIES


def build_strategy_own_plan(
    *,
    strategy: str,
    direction: str,
    entry: float,
    stop_loss: float | None,
    take_profit: float | None,
) -> PrecisionSLTPPlan:
    """Live plan for strategies validated on their own generate_signal() levels.

    BacktestEngine takes a strategy's stop and target verbatim, so every pass
    gold_1, gold_2_zero_reversal and carry_trade earned was earned on exactly
    these levels; rebuilding them structurally would void that evidence.
    Until 2026-09-14 the runner instead rejected every strategy outside
    SUPPORTED_STRATEGIES as UNSUPPORTED_STRATEGY, so none of them ever traded.
    """

    strategy = str(strategy).strip().lower()
    direction = _normalize_direction(direction)
    entry = float(entry)

    if stop_loss is None or take_profit is None:
        return _reject(
            reason="STRATEGY_PLAN_MISSING_LEVELS",
            strategy=strategy,
            direction=direction,
            entry=entry,
        )

    stop = float(stop_loss)
    target = float(take_profit)

    if not all(math.isfinite(v) and v > 0.0 for v in (entry, stop, target)):
        return _reject(
            reason="STRATEGY_PLAN_INVALID_LEVELS",
            strategy=strategy,
            direction=direction,
            entry=entry,
        )

    geometry_ok = (
        stop < entry < target
        if direction == "long"
        else target < entry < stop
    )
    if not geometry_ok:
        return _reject(
            reason="STRATEGY_PLAN_INVALID_GEOMETRY",
            strategy=strategy,
            direction=direction,
            entry=entry,
            invalidation=stop,
        )

    stop_distance = abs(entry - stop)
    target_distance = abs(target - entry)

    return PrecisionSLTPPlan(
        accepted=True,
        reason="STRATEGY_OWN_PLAN_OK",
        strategy=strategy,
        direction=direction,
        entry=entry,
        stop_loss=stop,
        take_profit=target,
        risk_reward=target_distance / stop_distance,
        invalidation=stop,
        target_basis="STRATEGY_VALIDATED_PLAN",
        stop_distance=stop_distance,
        target_distance=target_distance,
    )


def build_precision_sl_tp_plan(
    *,
    strategy: str,
    direction: str,
    entry: float,
    primary_candles: Iterable[Any],
    context_candles: Iterable[Any] | None = None,
    spread_price: float = 0.0,

    # IMPORTANT:
    # This is NOT an ATR stop.
    #
    # Market range is used only to REJECT a stop
    # that is too far away.
    #
    # It NEVER widens the SL.
    #
    # None => use the per-strategy tuned value (see
    # STRATEGY_MAX_STOP_MEDIAN_RANGE above). Pass a float only to
    # override it explicitly, e.g. when sweeping values in a backtest.
    max_stop_median_range: float | None = None,
) -> PrecisionSLTPPlan:

    strategy = (
        str(
            strategy
        )
        .strip()
        .lower()
    )

    direction = (
        _normalize_direction(
            direction
        )
    )

    entry = float(
        entry
    )

    if max_stop_median_range is None:
        max_stop_median_range = (
            STRATEGY_MAX_STOP_MEDIAN_RANGE.get(
                strategy,
                DEFAULT_MAX_STOP_MEDIAN_RANGE,
            )
        )

    candles = list(
        primary_candles
    )

    context = list(
        context_candles
        or []
    )


    if strategy not in SUPPORTED_STRATEGIES:

        return _reject(
            reason="UNSUPPORTED_STRATEGY",
            strategy=strategy,
            direction=direction,
            entry=entry,
        )


    if not math.isfinite(entry) or entry <= 0.0:

        # math.isfinite() is required here, not just entry <= 0.0: a NaN or
        # inf entry compares False against every ordering check (Python's
        # NaN semantics), so `entry <= 0.0` alone silently lets it through.
        # The gold-scalp branch below has no later geometry assertion to
        # catch that the way the general structural path does.
        return _reject(
            reason="INVALID_ENTRY",
            strategy=strategy,
            direction=direction,
            entry=entry,
        )


    if len(
        candles
    ) < 20:

        return _reject(
            reason="NOT_ENOUGH_CANDLES",
            strategy=strategy,
            direction=direction,
            entry=entry,
        )


    market_range = (
        _median_range(
            candles
        )
    )


    if market_range <= 0.0:

        return _reject(
            reason="INVALID_MARKET_RANGE",
            strategy=strategy,
            direction=direction,
            entry=entry,
        )


    spread = max(
        0.0,
        float(
            spread_price
        ),
    )


    # If spread itself is already huge relative
    # to normal candle movement, reject.
    #
    # We DO NOT widen the stop to compensate.

    if (
        spread
        / market_range
        > 0.20
    ):

        return _reject(
            reason="SPREAD_TOO_LARGE",
            strategy=strategy,
            direction=direction,
            entry=entry,
            median_candle_range=(
                market_range
            ),
        )


    # ==================================================
    # GOLD SCALP DEMO PLAN
    #
    # Rule (revised 2026-08-21, see GOLD_SCALP_STOP_RANGE_MULT comment):
    # - SL = 2x the median of the last 40 candles' range, floored at
    #   GOLD_SCALP_MIN_STOP_DISTANCE
    # - TP = 1:2 = 2x that stop distance
    #
    # The signal/market-regime checks happen before this function. Spread,
    # account risk, total exposure, news, and DEMO-only execution gates remain
    # authoritative after the plan is built.
    # ==================================================

    if strategy in GOLD_SCALP_STRATEGIES:

        stop_distance = max(
            GOLD_SCALP_MIN_STOP_DISTANCE,
            GOLD_SCALP_STOP_RANGE_MULT * market_range,
        )
        target_distance = stop_distance * GOLD_SCALP_RISK_REWARD

        if (
            spread > 0.0
            and spread / stop_distance > 0.15
        ):

            return _reject(
                reason="SPREAD_TOO_LARGE_VS_STOP",
                strategy=strategy,
                direction=direction,
                entry=entry,
                stop_distance=stop_distance,
                target_distance=target_distance,
                safety_buffer=0.0,
                median_candle_range=market_range,
            )

        if direction == "long":
            stop_loss = entry - stop_distance
            take_profit = entry + target_distance
        else:
            stop_loss = entry + stop_distance
            take_profit = entry - target_distance

        return PrecisionSLTPPlan(
            accepted=True,
            reason="PRECISION_PLAN_OK",
            strategy=strategy,
            direction=direction,
            entry=entry,
            stop_loss=stop_loss,
            take_profit=take_profit,
            risk_reward=GOLD_SCALP_RISK_REWARD,
            invalidation=stop_loss,
            target_basis="GOLD_RANGE_2X_1_TO_2",
            trap_state="CLEAR",
            entry_quality="PRODUCT_RULE",
            stop_distance=stop_distance,
            target_distance=target_distance,
            safety_buffer=0.0,
            median_candle_range=market_range,
        )


    # Very small structural safety buffer.
    #
    # Never greater than 15% of the recent
    # median candle range.

    safety_buffer = min(
        max(
            (
                spread
                * 1.5
            ),
            (
                market_range
                * 0.05
            ),
        ),
        (
            market_range
            * 0.15
        ),
    )


    recent = (
        candles[
            -5:
        ]
    )


    trap_state = "CLEAR"

    invalidation: float | None = None

    target: float | None = None

    target_basis: str | None = None


    # ==================================================
    # BREAKOUT STRATEGIES
    #
    # Breakout is NOT immediate entry.
    #
    # Need:
    # - confirmed close outside
    # - retest
    # - no fake-breakout return
    # ==================================================

    if strategy in BREAKOUT_STRATEGIES:

        if len(
            candles
        ) < 30:

            return _reject(
                reason=(
                    "NOT_ENOUGH_BREAKOUT_HISTORY"
                ),
                strategy=strategy,
                direction=direction,
                entry=entry,
                median_candle_range=(
                    market_range
                ),
            )


        base = (
            candles[
                -30:-4
            ]
        )

        recent_breakout = (
            candles[
                -4:
            ]
        )

        tolerance = (
            market_range
            * 0.15
        )


        if direction == "long":

            breakout_level = max(
                _value(
                    candle,
                    "high",
                )
                for candle
                in base
            )


            fake_breakout = any(
                (
                    _value(
                        candle,
                        "high",
                    )
                    >
                    (
                        breakout_level
                        + tolerance
                    )
                )
                and
                (
                    _value(
                        candle,
                        "close",
                    )
                    <= breakout_level
                )
                for candle
                in recent_breakout
            )


            if fake_breakout:

                return _reject(
                    reason="FAKE_BREAKOUT",
                    strategy=strategy,
                    direction=direction,
                    entry=entry,
                    trap_state=(
                        "FAKE_BREAKOUT"
                    ),
                    median_candle_range=(
                        market_range
                    ),
                )


            confirmed_breakout = any(
                _value(
                    candle,
                    "close",
                )
                > breakout_level

                for candle
                in recent_breakout
            )


            if not confirmed_breakout:

                return _reject(
                    reason=(
                        "NO_CONFIRMED_BREAKOUT"
                    ),
                    strategy=strategy,
                    direction=direction,
                    entry=entry,
                    median_candle_range=(
                        market_range
                    ),
                )


            retest = any(
                (
                    _value(
                        candle,
                        "low",
                    )
                    <=
                    (
                        breakout_level
                        + tolerance
                    )
                )
                and
                (
                    _value(
                        candle,
                        "close",
                    )
                    > breakout_level
                )

                for candle
                in recent_breakout
            )


            if not retest:

                return _reject(
                    reason="WAIT_FOR_RETEST",
                    strategy=strategy,
                    direction=direction,
                    entry=entry,
                    median_candle_range=(
                        market_range
                    ),
                )


            invalidation = min(
                _value(
                    candle,
                    "low",
                )
                for candle
                in recent_breakout
            )


            next_structure = (
                _nearest_structure_above(
                    candles,
                    context,
                    entry,
                )
            )


            base_low = min(
                _value(
                    candle,
                    "low",
                )
                for candle
                in base
            )


            measured_target = (
                breakout_level
                +
                (
                    breakout_level
                    - base_low
                )
            )


            target_candidates = [
                value
                for value
                in (
                    next_structure,
                    measured_target,
                )
                if (
                    value is not None
                    and value > entry
                )
            ]


            if target_candidates:

                target = min(
                    target_candidates
                )


            target_basis = (
                "NEXT_STRUCTURE_OR_"
                "MEASURED_BREAKOUT"
            )


        else:

            breakout_level = min(
                _value(
                    candle,
                    "low",
                )
                for candle
                in base
            )


            fake_breakout = any(
                (
                    _value(
                        candle,
                        "low",
                    )
                    <
                    (
                        breakout_level
                        - tolerance
                    )
                )
                and
                (
                    _value(
                        candle,
                        "close",
                    )
                    >= breakout_level
                )
                for candle
                in recent_breakout
            )


            if fake_breakout:

                return _reject(
                    reason="FAKE_BREAKOUT",
                    strategy=strategy,
                    direction=direction,
                    entry=entry,
                    trap_state=(
                        "FAKE_BREAKOUT"
                    ),
                    median_candle_range=(
                        market_range
                    ),
                )


            confirmed_breakout = any(
                _value(
                    candle,
                    "close",
                )
                < breakout_level

                for candle
                in recent_breakout
            )


            if not confirmed_breakout:

                return _reject(
                    reason=(
                        "NO_CONFIRMED_BREAKOUT"
                    ),
                    strategy=strategy,
                    direction=direction,
                    entry=entry,
                    median_candle_range=(
                        market_range
                    ),
                )


            retest = any(
                (
                    _value(
                        candle,
                        "high",
                    )
                    >=
                    (
                        breakout_level
                        - tolerance
                    )
                )
                and
                (
                    _value(
                        candle,
                        "close",
                    )
                    < breakout_level
                )

                for candle
                in recent_breakout
            )


            if not retest:

                return _reject(
                    reason="WAIT_FOR_RETEST",
                    strategy=strategy,
                    direction=direction,
                    entry=entry,
                    median_candle_range=(
                        market_range
                    ),
                )


            invalidation = max(
                _value(
                    candle,
                    "high",
                )
                for candle
                in recent_breakout
            )


            next_structure = (
                _nearest_structure_below(
                    candles,
                    context,
                    entry,
                )
            )


            base_high = max(
                _value(
                    candle,
                    "high",
                )
                for candle
                in base
            )


            measured_target = (
                breakout_level
                -
                (
                    base_high
                    - breakout_level
                )
            )


            target_candidates = [
                value
                for value
                in (
                    next_structure,
                    measured_target,
                )
                if (
                    value is not None
                    and value < entry
                )
            ]


            if target_candidates:

                target = max(
                    target_candidates
                )


            target_basis = (
                "NEXT_STRUCTURE_OR_"
                "MEASURED_BREAKOUT"
            )


    # ==================================================
    # MEAN REVERSION
    #
    # SL:
    # recent structural extreme
    #
    # TP:
    # recent price mean first
    # opposing structure fallback
    # ==================================================

    elif (
        strategy
        in MEAN_REVERSION_STRATEGIES
    ):

        if direction == "long":

            invalidation = min(
                _value(
                    candle,
                    "low",
                )
                for candle
                in recent
            )

        else:

            invalidation = max(
                _value(
                    candle,
                    "high",
                )
                for candle
                in recent
            )


        recent_mean = float(
            median(
                [
                    _value(
                        candle,
                        "close",
                    )
                    for candle
                    in candles[-20:]
                ]
            )
        )


        if (
            direction == "long"
            and recent_mean > entry
        ):

            target = (
                recent_mean
            )

            target_basis = (
                "RECENT_PRICE_MEAN"
            )


        elif (
            direction == "short"
            and recent_mean < entry
        ):

            target = (
                recent_mean
            )

            target_basis = (
                "RECENT_PRICE_MEAN"
            )


        else:

            if direction == "long":

                target = (
                    _nearest_structure_above(
                        candles,
                        context,
                        entry,
                    )
                )

            else:

                target = (
                    _nearest_structure_below(
                        candles,
                        context,
                        entry,
                    )
                )


            target_basis = (
                "OPPOSING_STRUCTURE"
            )


    # ==================================================
    # SUPPORT / RESISTANCE REJECTION
    # ==================================================

    elif (
        strategy
        in SUPPORT_RESISTANCE_STRATEGIES
    ):

        sweep = (
            detect_liquidity_sweep(
                candles=candles,
                direction=direction,
            )
        )


        if sweep:

            trap_state = (
                "LIQUIDITY_SWEEP_CONFIRMED"
            )


        if direction == "long":

            invalidation = min(
                _value(
                    candle,
                    "low",
                )
                for candle
                in recent
            )

            target = (
                _nearest_structure_above(
                    candles,
                    context,
                    entry,
                )
            )

        else:

            invalidation = max(
                _value(
                    candle,
                    "high",
                )
                for candle
                in recent
            )

            target = (
                _nearest_structure_below(
                    candles,
                    context,
                    entry,
                )
            )


        target_basis = (
            "OPPOSING_STRUCTURE"
        )


    # ==================================================
    # EMA TREND / MACD MOMENTUM
    #
    # SL:
    # latest confirmed pullback swing
    #
    # TP:
    # next confirmed market structure
    # ==================================================

    elif (
        strategy
        in TREND_MOMENTUM_STRATEGIES
    ):

        if direction == "long":

            invalidation = (
                _latest_pivot_below(
                    candles,
                    entry,
                )
            )

            target = (
                _nearest_structure_above(
                    candles,
                    context,
                    entry,
                )
            )

        else:

            invalidation = (
                _latest_pivot_above(
                    candles,
                    entry,
                )
            )

            target = (
                _nearest_structure_below(
                    candles,
                    context,
                    entry,
                )
            )


        target_basis = (
            "NEXT_MARKET_STRUCTURE"
        )


    # ==================================================
    # FINAL STRUCTURAL VALIDATION
    # ==================================================

    if invalidation is None:

        return _reject(
            reason=(
                "NO_STRUCTURAL_INVALIDATION"
            ),
            strategy=strategy,
            direction=direction,
            entry=entry,
            target_basis=(
                target_basis
            ),
            trap_state=(
                trap_state
            ),
            safety_buffer=(
                safety_buffer
            ),
            median_candle_range=(
                market_range
            ),
        )


    if target is None:

        return _reject(
            reason=(
                "NO_REAL_MARKET_TARGET"
            ),
            strategy=strategy,
            direction=direction,
            entry=entry,
            invalidation=(
                invalidation
            ),
            target_basis=(
                target_basis
            ),
            trap_state=(
                trap_state
            ),
            safety_buffer=(
                safety_buffer
            ),
            median_candle_range=(
                market_range
            ),
        )


    if direction == "long":

        stop_loss = (
            invalidation
            - safety_buffer
        )

        take_profit = (
            target
        )

        valid_geometry = (
            stop_loss
            < entry
            < take_profit
        )

    else:

        stop_loss = (
            invalidation
            + safety_buffer
        )

        take_profit = (
            target
        )

        valid_geometry = (
            take_profit
            < entry
            < stop_loss
        )


    if not valid_geometry:

        return _reject(
            reason="INVALID_GEOMETRY",
            strategy=strategy,
            direction=direction,
            entry=entry,
            invalidation=(
                invalidation
            ),
            target_basis=(
                target_basis
            ),
            trap_state=(
                trap_state
            ),
            safety_buffer=(
                safety_buffer
            ),
            median_candle_range=(
                market_range
            ),
        )


    stop_distance = abs(
        entry
        - stop_loss
    )

    target_distance = abs(
        take_profit
        - entry
    )


    if (
        stop_distance <= 0.0
        or target_distance <= 0.0
    ):

        return _reject(
            reason="INVALID_DISTANCE",
            strategy=strategy,
            direction=direction,
            entry=entry,
        )


    # ==================================================
    # ZERO-REFLECTION / LOW-MAE GOAL
    #
    # IMPORTANT:
    #
    # If structural stop is far:
    # REJECT / WAIT.
    #
    # NEVER widen SL.
    # ==================================================

    stop_range_ratio = (
        stop_distance
        / market_range
    )


    if (
        stop_range_ratio
        > max_stop_median_range
    ):

        return _reject(
            reason=(
                "STOP_TOO_FAR_WAIT_OR_REJECT"
            ),
            strategy=strategy,
            direction=direction,
            entry=entry,
            invalidation=(
                invalidation
            ),
            target_basis=(
                target_basis
            ),
            trap_state=(
                trap_state
            ),
            stop_distance=(
                stop_distance
            ),
            target_distance=(
                target_distance
            ),
            safety_buffer=(
                safety_buffer
            ),
            median_candle_range=(
                market_range
            ),
        )


    # Existing execution uses a 15% maximum
    # spread-vs-stop fraction.
    #
    # Keep the same safety idea here.

    if (
        spread > 0.0
        and
        (
            spread
            / stop_distance
        )
        > 0.15
    ):

        return _reject(
            reason=(
                "SPREAD_TOO_LARGE_VS_STOP"
            ),
            strategy=strategy,
            direction=direction,
            entry=entry,
            invalidation=(
                invalidation
            ),
            target_basis=(
                target_basis
            ),
            trap_state=(
                trap_state
            ),
            stop_distance=(
                stop_distance
            ),
            target_distance=(
                target_distance
            ),
            safety_buffer=(
                safety_buffer
            ),
            median_candle_range=(
                market_range
            ),
        )


    actual_rr = (
        target_distance
        / stop_distance
    )


    return PrecisionSLTPPlan(
        accepted=True,
        reason="PRECISION_PLAN_OK",
        strategy=strategy,
        direction=direction,
        entry=entry,
        stop_loss=(
            stop_loss
        ),
        take_profit=(
            take_profit
        ),
        risk_reward=(
            actual_rr
        ),
        invalidation=(
            invalidation
        ),
        target_basis=(
            target_basis
        ),
        trap_state=(
            trap_state
        ),
        entry_quality=(
            _entry_quality(
                stop_range_ratio
            )
        ),
        stop_distance=(
            stop_distance
        ),
        target_distance=(
            target_distance
        ),
        safety_buffer=(
            safety_buffer
        ),
        median_candle_range=(
            market_range
        ),
    )
