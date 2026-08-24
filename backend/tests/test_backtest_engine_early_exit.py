"""Real tests for BacktestEngine's opt-in early-exit / max-hold-bars
feature (added 2026-08-24 for gold_2_zero_reversal's "hit and run"
scalp exit - see BacktestConfig's docstring). Both new fields default
to None/disabled, so every other strategy's backtest must behave
identically to before this feature existed - that's the first thing
these tests confirm."""

from __future__ import annotations

import pandas as pd

from ai_trading_engine.backtest.engine import BacktestConfig, BacktestEngine
from ai_trading_engine.strategies.base import Direction, Signal, Strategy


class _OneShotStrategy(Strategy):
    """Fires exactly one fixed signal at a chosen bar, never again."""

    name = "one_shot_test_strategy"
    min_bars_required = 3

    def __init__(self, fire_at_index: int, signal: Signal):
        self.fire_at_index = fire_at_index
        self.signal = signal
        self._fired = False

    def generate_signal(self, df: pd.DataFrame, symbol: str):
        if self._fired:
            return None
        if len(df) - 1 == self.fire_at_index:
            self._fired = True
            return self.signal
        return None


def _candles(rows: list[tuple[float, float, float, float]]) -> pd.DataFrame:
    index = pd.date_range("2026-01-01", periods=len(rows), freq="min", tz="UTC")
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=index)


def _base_config(**overrides) -> BacktestConfig:
    defaults = dict(
        initial_balance=10_000.0, spread_pips=0.0, slippage_pips=0.0,
        pip_size=0.10, pip_value_per_lot=10.0, risk_per_trade_pct=1.0,
        lot_step=0.01, volume_min=0.01, volume_max=100.0,
        allow_multiple_open=False, close_open_trade_at_end=False,
    )
    defaults.update(overrides)
    return BacktestConfig(**defaults)


def test_default_config_leaves_normal_sl_tp_behaviour_unchanged():
    # entry at bar 3 close=100, SL=95 (risk=5), TP=110 (2R). Bar 4 touches
    # TP directly - with no early-exit/max-hold configured, this must
    # behave exactly as before the feature existed: takes the full TP.
    rows = [
        (100, 101, 99, 100), (100, 101, 99, 100), (100, 101, 99, 100),
        (100, 100, 99, 100),          # bar 3: signal fires here (index 3)
        (100, 111, 100, 111),         # bar 4: touches TP=110
    ]
    df = _candles(rows)
    signal = Signal(Direction.LONG, 100.0, 95.0, 110.0, "one_shot_test_strategy", "test")
    strategy = _OneShotStrategy(fire_at_index=3, signal=signal)
    engine = BacktestEngine(_base_config())  # max_hold_bars/early_exit_r_multiple both None

    result = engine.run(df, strategy, "TEST")
    trades = result["trades"]

    assert len(trades) == 1
    assert trades.iloc[0]["exit_reason"] == "take_profit"
    assert trades.iloc[0]["exit_price"] == 110.0


def test_early_exit_r_multiple_banks_profit_before_static_tp():
    # Same setup (risk=5, static TP=110=2R), but early_exit_r_multiple=1.0
    # means 1R=105 should be taken the moment it's touched, even though
    # the same bar's high (111) would also have reached the full TP.
    rows = [
        (100, 101, 99, 100), (100, 101, 99, 100), (100, 101, 99, 100),
        (100, 100, 99, 100),          # bar 3: signal fires here
        (100, 111, 100, 111),         # bar 4: touches both 1R (105) and TP (110)
    ]
    df = _candles(rows)
    signal = Signal(Direction.LONG, 100.0, 95.0, 110.0, "one_shot_test_strategy", "test")
    strategy = _OneShotStrategy(fire_at_index=3, signal=signal)
    engine = BacktestEngine(_base_config(early_exit_r_multiple=1.0))

    result = engine.run(df, strategy, "TEST")
    trades = result["trades"]

    assert len(trades) == 1
    assert trades.iloc[0]["exit_reason"] == "early_take_profit"
    assert trades.iloc[0]["exit_price"] == 105.0


def test_stop_loss_still_wins_over_early_exit_in_the_same_bar():
    # A bar whose low breaches SL and whose high would also touch the
    # early-exit level - SL must still win (existing "worst case first"
    # convention), matching the plain-TP-vs-SL tie-break already there.
    rows = [
        (100, 101, 99, 100), (100, 101, 99, 100), (100, 101, 99, 100),
        (100, 100, 99, 100),          # bar 3: signal fires here
        (100, 111, 90, 95),           # bar 4: low=90 breaches SL=95, high=111 would hit 1R=105
    ]
    df = _candles(rows)
    signal = Signal(Direction.LONG, 100.0, 95.0, 110.0, "one_shot_test_strategy", "test")
    strategy = _OneShotStrategy(fire_at_index=3, signal=signal)
    engine = BacktestEngine(_base_config(early_exit_r_multiple=1.0))

    result = engine.run(df, strategy, "TEST")
    trades = result["trades"]

    assert len(trades) == 1
    assert trades.iloc[0]["exit_reason"] == "stop_loss"
    assert trades.iloc[0]["exit_price"] == 95.0


def test_max_hold_bars_force_closes_a_stalling_trade():
    # Entry at bar 3. Price goes nowhere (never touches SL, early level,
    # or TP) for the next 2 bars. max_hold_bars=2 means the position
    # must be force-closed at bar 5's close ("hit and run" - don't let
    # a non-moving scalp ride indefinitely).
    rows = [
        (100, 101, 99, 100), (100, 101, 99, 100), (100, 101, 99, 100),
        (100, 100, 99, 100),          # bar 3: signal fires here (entry_bar_index=3)
        (100, 101, 99, 100.5),        # bar 4: entry_bar_index+1, still within window
        (100.5, 101, 99.5, 100.8),    # bar 5: entry_bar_index+2 -> hits max_hold_bars, force close
    ]
    df = _candles(rows)
    signal = Signal(Direction.LONG, 100.0, 95.0, 110.0, "one_shot_test_strategy", "test")
    strategy = _OneShotStrategy(fire_at_index=3, signal=signal)
    engine = BacktestEngine(_base_config(max_hold_bars=2, early_exit_r_multiple=1.0))

    result = engine.run(df, strategy, "TEST")
    trades = result["trades"]

    assert len(trades) == 1
    assert trades.iloc[0]["exit_reason"] == "time_stop"
    assert trades.iloc[0]["exit_price"] == 100.8
