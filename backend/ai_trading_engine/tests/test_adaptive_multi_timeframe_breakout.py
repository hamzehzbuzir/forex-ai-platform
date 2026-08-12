from __future__ import annotations

import numpy as np
import pandas as pd

from ai_trading_engine.strategies import (
    STRATEGY_REGISTRY,
)

from ai_trading_engine.strategies.adaptive_multi_timeframe_breakout import (
    AdaptiveMultiTimeframeBreakout,
)


def _bullish_breakout_frame(
    rows: int = 300,
) -> pd.DataFrame:

    index = pd.date_range(
        "2025-01-01",
        periods=rows,
        freq="h",
        tz="UTC",
    )

    # Strong established bullish trend first.
    close = (
        1.1000
        + np.arange(rows) * 0.00020
    )

    # --------------------------------------------------------
    # Important:
    # Create a short consolidation BEFORE the final breakout.
    #
    # Without this consolidation, every candle in the synthetic
    # uptrend is already breaking the previous channel high,
    # so the final candle is not a NEW breakout event.
    # --------------------------------------------------------

    consolidation_bars = 10

    anchor = close[
        -consolidation_bars - 1
    ]

    close[
        -consolidation_bars:-1
    ] = (
        anchor
        + np.linspace(
            0.00002,
            0.00018,
            consolidation_bars - 1,
        )
    )

    # Genuine new breakout on the final closed candle.
    close[-1] = (
        anchor + 0.00150
    )

    frame = pd.DataFrame(
        {
            "open": (
                close - 0.00005
            ),

            "high": (
                close + 0.00010
            ),

            "low": (
                close - 0.00010
            ),

            "close": close,

            "volume": np.full(
                rows,
                1000.0,
            ),
        },
        index=index,
    )

    return frame


def test_strategy_registered():

    assert (
        "adaptive_multi_timeframe_breakout"
        in STRATEGY_REGISTRY
    )

    assert len(STRATEGY_REGISTRY) == 6


def test_bullish_breakout_signal():

    strategy = (
        AdaptiveMultiTimeframeBreakout()
    )

    frame = _bullish_breakout_frame()

    signal = strategy.generate_signal(
        frame,
        "GBPUSD",
    )

    assert signal is not None

    assert signal.direction.value == "long"

    assert (
        signal.strategy_name
        == "adaptive_multi_timeframe_breakout"
    )

    assert 0.0 <= signal.raw_score <= 1.0

    assert signal.risk_reward >= 2.0

    assert signal.stop_loss < signal.entry_price

    assert signal.take_profit > signal.entry_price


def test_higher_timeframe_conflict_rejects():

    strategy = (
        AdaptiveMultiTimeframeBreakout()
    )

    primary = _bullish_breakout_frame()

    higher = _bullish_breakout_frame()

    # Force higher timeframe into a bearish trend.
    higher["close"] = (
        higher["close"].iloc[::-1].to_numpy()
    )

    higher["open"] = (
        higher["close"] + 0.00005
    )

    higher["high"] = (
        higher[["open", "close"]].max(axis=1)
        + 0.00010
    )

    higher["low"] = (
        higher[["open", "close"]].min(axis=1)
        - 0.00010
    )

    signal = (
        strategy.generate_signal_with_context(
            primary,
            "GBPUSD",
            context_candles={
                "H4": higher,
            },
        )
    )

    assert signal is None
