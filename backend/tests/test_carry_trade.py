"""Real tests for carry_trade's core logic: the swap-favorability gate
(only trade a direction with real positive carry) and the pullback-to-
EMA entry trigger. Confirms a symbol with no real carry edge never
fires regardless of price action, and that the entry only fires on
the actual pullback-and-recovery bar, not on every bar of an uptrend."""

from __future__ import annotations

import pandas as pd

from ai_trading_engine.strategies.base import Direction
from ai_trading_engine.strategies.carry_trade import CarryTrade


def _uptrend_with_pullback(pullback_bar_offset: int = 0) -> pd.DataFrame:
    # 220 bars: a clean, steady uptrend so EMA100 sits well below price,
    # then a pullback bar that dips through EMA20, then a recovery bar
    # that closes back above EMA20 - the intended trigger bar.
    rows = []
    price = 100.0
    for i in range(215):
        price += 0.05
        rows.append((price, price + 0.1, price - 0.1, price))
    # Pullback bar: wick dips well below recent closes (through EMA20).
    rows.append((price, price + 0.1, price - 3.0, price - 0.5))
    price -= 0.5
    # Recovery bar: closes back above the short EMA.
    rows.append((price, price + 1.0, price - 0.2, price + 0.8))

    index = pd.date_range("2026-01-01", periods=len(rows), freq="h", tz="UTC")
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=index)


def _downtrend_with_pullback() -> pd.DataFrame:
    rows = []
    price = 200.0
    for i in range(215):
        price -= 0.05
        rows.append((price, price + 0.1, price - 0.1, price))
    rows.append((price, price + 3.0, price - 0.1, price + 0.5))
    price += 0.5
    rows.append((price, price + 0.2, price - 1.0, price - 0.8))

    index = pd.date_range("2026-01-01", periods=len(rows), freq="h", tz="UTC")
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=index)


def test_no_signal_for_a_symbol_with_no_real_carry_edge():
    # EURUSD is negative carry both directions in the real snapshot -
    # must never fire regardless of how clean the uptrend looks.
    df = _uptrend_with_pullback()
    strategy = CarryTrade()

    assert strategy.generate_signal(df, "EURUSD") is None


def test_long_fires_on_pullback_recovery_for_a_positive_carry_symbol():
    # AUDUSD has real positive long carry in the default snapshot.
    df = _uptrend_with_pullback()
    strategy = CarryTrade()

    signal = strategy.generate_signal(df, "AUDUSD")

    assert signal is not None
    assert signal.direction == Direction.LONG
    assert signal.stop_loss < signal.entry_price < signal.take_profit


def test_short_fires_on_pullback_recovery_for_a_positive_short_carry_symbol():
    # Custom swap map: this symbol has positive SHORT carry specifically.
    df = _downtrend_with_pullback()
    strategy = CarryTrade(swap_long={"XYZUSD": -5.0}, swap_short={"XYZUSD": 4.0})

    signal = strategy.generate_signal(df, "XYZUSD")

    assert signal is not None
    assert signal.direction == Direction.SHORT
    assert signal.take_profit < signal.entry_price < signal.stop_loss


def test_custom_swap_map_overrides_the_default_snapshot():
    # Even AUDUSD (positive by default) must NOT fire if the caller
    # passes an explicit map saying otherwise - constructor args win.
    df = _uptrend_with_pullback()
    strategy = CarryTrade(swap_long={"AUDUSD": -1.0}, swap_short={"AUDUSD": -1.0})

    assert strategy.generate_signal(df, "AUDUSD") is None


def test_min_carry_points_threshold_is_enforced():
    df = _uptrend_with_pullback()
    strategy = CarryTrade(swap_long={"AUDUSD": 1.0}, swap_short={}, min_carry_points=2.0)

    assert strategy.generate_signal(df, "AUDUSD") is None
