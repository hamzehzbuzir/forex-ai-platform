"""Covers the per-strategy max_stop_median_range resolution added
2026-09-02.

That threshold decides whether a structurally-derived stop is "too far"
and the whole setup gets thrown away. It used to be a single global 1.75
for every strategy; real backtests through the live SL/TP path showed
3.00 is better for rsi_bollinger_mean_reversion (PF 1.332 -> 1.372) and
worse for macd_momentum (PF 1.269 -> 1.049), so it is now looked up per
strategy. These tests pin that lookup, since getting it wrong silently
changes how many setups every approved strategy is allowed to take.
"""

import pytest

from app.services.precision_sl_tp import (
    DEFAULT_MAX_STOP_MEDIAN_RANGE,
    STRATEGY_MAX_STOP_MEDIAN_RANGE,
    build_precision_sl_tp_plan,
)


def candles_with_stop_at_2_5x_range() -> list[dict[str, float]]:
    """40 candles of median range 1.0, whose last five bottom out 2.45
    below a 100.0 entry.

    With the module's own safety buffer (0.05 here) that puts the stop
    2.50 below entry - i.e. a stop_range_ratio of 2.50, which sits
    deliberately between the old global 1.75 and the tuned 3.00 so the
    two thresholds give opposite answers on identical input.
    """
    body = [
        {"open": 101.0, "high": 101.5, "low": 100.5, "close": 101.0}
        for _ in range(35)
    ]
    recent = [
        {"open": 98.0, "high": 98.55, "low": 97.55, "close": 98.0}
        for _ in range(5)
    ]
    return body + recent


def test_rsi_bollinger_gets_the_widened_three_x_threshold() -> None:
    # 2.50x the median range would be rejected under the old global
    # 1.75; accepted here only because the per-strategy lookup returns
    # 3.00 for this strategy.
    plan = build_precision_sl_tp_plan(
        strategy="rsi_bollinger_mean_reversion",
        direction="long",
        entry=100.0,
        primary_candles=candles_with_stop_at_2_5x_range(),
        context_candles=candles_with_stop_at_2_5x_range(),
        spread_price=0.02,
    )

    assert plan.accepted is True
    assert plan.reason == "PRECISION_PLAN_OK"
    assert plan.stop_loss == pytest.approx(97.50)
    assert plan.stop_distance == pytest.approx(2.50)


def test_the_same_setup_is_rejected_at_the_old_global_threshold() -> None:
    # Identical input, threshold forced back to the old global value:
    # the setup must now be thrown away entirely, which is exactly the
    # behaviour that was starving the approved strategies of trades.
    plan = build_precision_sl_tp_plan(
        strategy="rsi_bollinger_mean_reversion",
        direction="long",
        entry=100.0,
        primary_candles=candles_with_stop_at_2_5x_range(),
        context_candles=candles_with_stop_at_2_5x_range(),
        spread_price=0.02,
        max_stop_median_range=1.75,
    )

    assert plan.accepted is False
    assert plan.reason == "STOP_TOO_FAR_WAIT_OR_REJECT"


def test_unlisted_strategies_keep_the_original_default() -> None:
    # Only strategies with real backtest evidence for a different value
    # get one; everything else must stay on 1.75. macd_momentum in
    # particular was measured as worse at 3.00 and must not drift onto it.
    assert DEFAULT_MAX_STOP_MEDIAN_RANGE == 1.75
    assert "macd_momentum" not in STRATEGY_MAX_STOP_MEDIAN_RANGE
    assert STRATEGY_MAX_STOP_MEDIAN_RANGE["rsi_bollinger_mean_reversion"] == 3.00
