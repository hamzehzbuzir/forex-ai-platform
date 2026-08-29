"""Real tests for quick_scalp's RSI recovery-cross trigger - the core
logic this strategy exists for (trade frequency, not zone/structure
analysis). Confirms it fires on the crossing bar specifically, not on
every bar merely oversold/overbought (which would catch a falling
knife mid-plunge instead of the recovery)."""

from __future__ import annotations

import pandas as pd

from ai_trading_engine.strategies.base import Direction
from ai_trading_engine.strategies.quick_scalp import QuickScalp

_FLAT_PAD = [100.0] * 15  # padding so total bars clears min_bars_required=30


def _candles(closes: list[float]) -> pd.DataFrame:
    index = pd.date_range("2026-01-01", periods=len(closes), freq="5min", tz="UTC")
    rows = [(c, c + 0.05, c - 0.05, c) for c in closes]
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=index)


def test_no_signal_while_still_oversold_not_yet_recovered():
    # A sharp, sustained decline - RSI stays oversold throughout, never
    # crosses back up. Must NOT fire (that would be catching a falling
    # knife, not a recovery).
    decline = [100.0 - i * 0.8 for i in range(20)]
    df = _candles(_FLAT_PAD + decline)
    strategy = QuickScalp()

    assert strategy.generate_signal(df, "EURUSD") is None


def test_long_fires_on_the_recovery_bar_after_oversold():
    decline = [100.0 - i * 0.8 for i in range(20)]
    bounce = decline[-1] + 6.0  # one clear up-move after the decline
    df = _candles(_FLAT_PAD + decline + [bounce])
    strategy = QuickScalp()

    signal = strategy.generate_signal(df, "EURUSD")

    assert signal is not None
    assert signal.direction == Direction.LONG
    assert signal.stop_loss < signal.entry_price < signal.take_profit


def test_short_fires_on_the_recovery_bar_after_overbought():
    rally = [100.0 + i * 0.8 for i in range(20)]
    pullback = rally[-1] - 6.0
    df = _candles(_FLAT_PAD + rally + [pullback])
    strategy = QuickScalp()

    signal = strategy.generate_signal(df, "EURUSD")

    assert signal is not None
    assert signal.direction == Direction.SHORT
    assert signal.take_profit < signal.entry_price < signal.stop_loss


def test_direction_can_be_disabled_independently():
    decline = [100.0 - i * 0.8 for i in range(20)]
    bounce = decline[-1] + 6.0
    df = _candles(_FLAT_PAD + decline + [bounce])
    strategy = QuickScalp(allow_long=False)

    assert strategy.generate_signal(df, "EURUSD") is None
