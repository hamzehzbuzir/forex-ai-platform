"""Real test for VolatilitySqueezeBreakout's squeeze_recency_bars fix
(2026-08-26): production data showed this strategy logged zero live
trades in 7+ days while its regime-matched, same-timeframe sibling
(macd_momentum) fired twice in the same window. Root cause: the old
`was_squeezed = bandwidth.iloc[-2] <= threshold` required the squeeze
and the breakout to land on consecutive bars - this test pins down
that a squeeze several bars before the breakout bar (the realistic
case) is now caught, while a squeeze too far back still isn't."""

from __future__ import annotations

import pandas as pd

from ai_trading_engine.strategies.base import Direction
from ai_trading_engine.strategies.breakout import VolatilitySqueezeBreakout


def _build_squeeze_then_breakout(gap_bars: int) -> pd.DataFrame:
    # 250 bars of wide, noisy chop (well past min_bars_required=220,
    # and enough for the squeeze-lookback window to hold no NaNs), an
    # 8-bar tight squeeze, `gap_bars` bars where bandwidth expands back
    # out (the realistic "squeeze ended, then price broke out a few
    # bars later" case), then one explicit channel-breakout bar.
    rows = []
    price = 100.0
    for i in range(250):
        w = 2.0 if i % 2 == 0 else -2.0
        c = price + w
        rows.append((c, c + 0.3, c - 0.3, c))
    for i in range(8):
        c = price + (0.02 if i % 2 == 0 else -0.02)
        rows.append((c, c + 0.05, c - 0.05, c))
    for i in range(gap_bars):
        w = 3.0 if i % 2 == 0 else -3.0
        c = price + w
        rows.append((c, c + 0.3, c - 0.3, c))
    c = price + 6.0
    rows.append((c, c + 0.5, c - 0.5, c))

    index = pd.date_range("2026-01-01", periods=len(rows), freq="15min", tz="UTC")
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=index)


def test_squeeze_several_bars_before_breakout_now_fires():
    # 5-bar gap between the squeeze and the breakout - within the
    # widened recency window (5), but would fail the old bar(-2)-only
    # check (directly confirmed below against a recency_bars=1 config,
    # which reproduces the old behaviour on this exact data).
    df = _build_squeeze_then_breakout(gap_bars=5)

    old_style = VolatilitySqueezeBreakout(bb_period=5, squeeze_lookback=50, squeeze_recency_bars=1)
    fixed = VolatilitySqueezeBreakout(bb_period=5, squeeze_lookback=50, squeeze_recency_bars=5)

    assert old_style.generate_signal(df, "EURUSD") is None
    signal = fixed.generate_signal(df, "EURUSD")
    assert signal is not None
    assert signal.direction == Direction.LONG


def test_squeeze_outside_the_recency_window_still_does_not_fire():
    # Squeeze happened, but further back than squeeze_recency_bars
    # allows - must still reject (this isn't "any squeeze ever", it's
    # a bounded recency window).
    df = _build_squeeze_then_breakout(gap_bars=7)
    strategy = VolatilitySqueezeBreakout(bb_period=5, squeeze_lookback=50, squeeze_recency_bars=5)

    assert strategy.generate_signal(df, "EURUSD") is None
