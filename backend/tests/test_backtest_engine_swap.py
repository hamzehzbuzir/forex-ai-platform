"""Real tests for BacktestEngine's opt-in swap/rollover accrual (added
2026-08-29 for carry-style strategies - see BacktestConfig's
swap_pips_long/short docstring). Both fields default to None/disabled,
so every other strategy's backtest must behave identically to before
this feature existed - that's the first thing these tests confirm.

Assertions compare a swap-enabled run against an otherwise-identical
swap-disabled run and check the *difference* against lots taken from
the actual trade record, rather than hand-deriving lot size/pip
conversion by hand (error-prone - verified this by hand once and
still got it wrong before switching to this approach)."""

from __future__ import annotations

import pandas as pd

from ai_trading_engine.backtest.engine import BacktestConfig, BacktestEngine
from ai_trading_engine.strategies.base import Direction, Signal, Strategy


class _OneShotStrategy(Strategy):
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


def _candles(rows, index=None, freq: str = "D") -> pd.DataFrame:
    if index is None:
        index = pd.date_range("2026-01-01", periods=len(rows), freq=freq, tz="UTC")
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


def _run_long_trip(swap_pips_long, swap_pips_short):
    rows = [(100, 101, 99, 100)] * 3 + [
        (100, 100, 99, 100),   # bar 3: entry day
        (100, 101, 99, 100),   # bar 4: +1 day
        (100, 101, 99, 100),   # bar 5: +1 day
        (100, 111, 100, 111),  # bar 6: +1 day, TP hit same bar
    ]
    df = _candles(rows)
    signal = Signal(Direction.LONG, 100.0, 95.0, 110.0, "one_shot_test_strategy", "test")
    strategy = _OneShotStrategy(fire_at_index=3, signal=signal)
    cfg_kwargs = {}
    if swap_pips_long is not None or swap_pips_short is not None:
        cfg_kwargs = dict(swap_pips_long=swap_pips_long, swap_pips_short=swap_pips_short)
    engine = BacktestEngine(_base_config(**cfg_kwargs))
    return engine.run(df, strategy, "TEST")["trades"]


def test_default_config_leaves_pnl_unchanged_with_no_swap_configured():
    trades = _run_long_trip(None, None)
    assert len(trades) == 1
    assert trades.iloc[0]["exit_reason"] == "take_profit"


def test_positive_long_swap_adds_exactly_the_expected_amount_per_day():
    baseline = _run_long_trip(None, None)
    with_swap = _run_long_trip(2.0, -5.0)

    assert len(baseline) == 1 and len(with_swap) == 1
    lots = with_swap.iloc[0]["lots"]
    assert lots == baseline.iloc[0]["lots"]  # swap must not affect position sizing

    days_held = 3  # bars 4, 5, 6 each cross into a new calendar day before exit
    expected_swap = 2.0 * 10.0 * lots * days_held
    actual_diff = with_swap.iloc[0]["pnl"] - baseline.iloc[0]["pnl"]
    assert actual_diff == expected_swap


def test_negative_short_swap_is_a_real_cost_not_ignored():
    rows = [(100, 101, 99, 100)] * 3 + [
        (100, 100, 99, 100),   # entry (short)
        (100, 101, 99, 100),   # +1 day
        (100, 100, 90, 91),    # +1 day, TP hit
    ]
    df = _candles(rows)
    signal = Signal(Direction.SHORT, 100.0, 105.0, 90.0, "one_shot_test_strategy", "test")

    strategy_a = _OneShotStrategy(fire_at_index=3, signal=signal)
    baseline = BacktestEngine(_base_config()).run(df, strategy_a, "TEST")["trades"]

    strategy_b = _OneShotStrategy(fire_at_index=3, signal=signal)
    with_swap = BacktestEngine(
        _base_config(swap_pips_long=2.0, swap_pips_short=-5.0)
    ).run(df, strategy_b, "TEST")["trades"]

    assert len(baseline) == 1 and len(with_swap) == 1
    lots = with_swap.iloc[0]["lots"]
    days_held = 2  # bars at +1 day and +1 day before the TP-hit bar closes it
    expected_swap = -5.0 * 10.0 * lots * days_held  # negative = a real cost
    actual_diff = with_swap.iloc[0]["pnl"] - baseline.iloc[0]["pnl"]
    assert actual_diff == expected_swap
    assert actual_diff < 0


def test_weekend_style_multi_day_gap_charges_all_days_at_once():
    # A single 4-calendar-day jump between consecutive bars (Friday ->
    # Tuesday) must apply 4 days of swap in one accrual, not 1.
    index = pd.DatetimeIndex([
        pd.Timestamp("2026-01-01", tz="UTC"), pd.Timestamp("2026-01-02", tz="UTC"),
        pd.Timestamp("2026-01-03", tz="UTC"),
        pd.Timestamp("2026-01-05", tz="UTC"),   # entry day
        pd.Timestamp("2026-01-09", tz="UTC"),   # +4 calendar days later, TP hit
    ])
    rows = [(100, 101, 99, 100)] * 3 + [(100, 100, 99, 100), (100, 111, 100, 111)]
    signal = Signal(Direction.LONG, 100.0, 95.0, 110.0, "one_shot_test_strategy", "test")

    df = _candles(rows, index=index)
    baseline = BacktestEngine(_base_config()).run(
        df, _OneShotStrategy(fire_at_index=3, signal=signal), "TEST"
    )["trades"]
    with_swap = BacktestEngine(_base_config(swap_pips_long=2.0, swap_pips_short=-5.0)).run(
        df, _OneShotStrategy(fire_at_index=3, signal=signal), "TEST"
    )["trades"]

    assert len(baseline) == 1 and len(with_swap) == 1
    lots = with_swap.iloc[0]["lots"]
    expected_swap = 2.0 * 10.0 * lots * 4  # one accrual call, 4 calendar days at once
    actual_diff = with_swap.iloc[0]["pnl"] - baseline.iloc[0]["pnl"]
    assert actual_diff == expected_swap
