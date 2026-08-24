"""Backtest gold_1 (Gold1SupplyDemand) against real XAUUSD M1 history with
H4 structure context, using the shared BacktestEngine/compute_performance
pipeline. Read-only MT5 history only - no order_check/order_send.

gold_1 needs H4 structure alongside M1 entries, which BacktestEngine's
single-timeframe generate_signal() doesn't support directly. Adapter
pattern follows scripts/backtest_strategy6_10000.py's
Strategy6MTFBacktest: hold the full H4 series, no-lookahead-slice it to
what would actually be closed at the current M1 bar's close time, and
call generate_signal_with_context().

Performance note: BacktestEngine.run() passes a *growing* window
(df.iloc[:i+1]) into generate_signal() every step, and clears the
indicator cache every step (see engine.py's clear_indicator_cache()
call) - so any indicator computed on the full window is recomputed
from scratch every bar, which is O(n) per step / O(n^2) total. That's
fine at H1/H4 scale (~10k candles) but not at raw M1 scale (100k+
candles). gold_1's own logic only ever reads atr(df, 14).iloc[-1] and
df.iloc[-1] from the primary-timeframe frame (verified by reading
gold_supply_demand.py) - full M1 history back to bar 0 is never
needed. So this adapter trims the M1 window to a bounded tail before
calling the real strategy, which is behaviourally identical for
gold_1 and turns the M1 side back into O(1) per step.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import MetaTrader5 as mt5
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ai_trading_engine.backtest.engine import BacktestConfig, BacktestEngine
from ai_trading_engine.backtest.metrics import compute_performance
from ai_trading_engine.strategies.base import Strategy
from ai_trading_engine.strategies.gold_supply_demand import Gold1SupplyDemand

SYMBOL = "XAUUSD"
M1_COUNT = 400_000  # ~14 months - matches the already-validated short-only sample
H4_COUNT = 3_000
M1_TAIL_WINDOW = 220  # >> min_bars_required(60) and atr_period(14), see module docstring
MIN_H4_CONTEXT_BARS = 70


def rates_to_frame(rates) -> pd.DataFrame:
    frame = pd.DataFrame(rates)
    frame["timestamp"] = pd.to_datetime(frame["time"], unit="s", utc=True)
    return frame.set_index("timestamp").sort_index()


class Gold1MTFBacktest(Strategy):
    """BacktestEngine-compatible adapter: bounded M1 tail + no-lookahead H4 slice."""

    def __init__(self, h4: pd.DataFrame, **strategy_kwargs):
        self.base = Gold1SupplyDemand(**strategy_kwargs)
        self.name = self.base.name
        self.suitable_regimes = self.base.suitable_regimes
        self.min_bars_required = self.base.min_bars_required
        self.h4 = h4.sort_index()
        # MT5 timestamp = bar OPEN time, so an H4 bar opened at 08:00 is
        # only usable as closed context after 12:00.
        self.h4_close_times = self.h4.index + pd.Timedelta(hours=4)

    def generate_signal(self, df: pd.DataFrame, symbol: str):
        if not self.validate_data(df):
            return None

        m1_close_time = pd.Timestamp(df.index[-1])
        context_end = self.h4_close_times.searchsorted(m1_close_time, side="right")
        h4_context = self.h4.iloc[:context_end]
        if len(h4_context) < MIN_H4_CONTEXT_BARS:
            return None

        window = df.tail(M1_TAIL_WINDOW)
        return self.base.generate_signal_with_context(
            window, symbol, context_candles={"H4": h4_context}
        )


def main():
    import sys as _sys
    strategy_kwargs = {}
    if "--short-only" in _sys.argv:
        strategy_kwargs = {"allow_long": False, "allow_short": True}
    elif "--long-only" in _sys.argv:
        strategy_kwargs = {"allow_long": True, "allow_short": False}
    elif "--long-only-first-touch" in _sys.argv:
        strategy_kwargs = {"allow_long": True, "allow_short": False, "long_zone_touch_limit": 1}

    if not mt5.initialize():
        raise RuntimeError(f"MT5 initialize failed: {mt5.last_error()}")
    try:
        mt5.symbol_select(SYMBOL, True)
        m1 = rates_to_frame(mt5.copy_rates_from_pos(SYMBOL, mt5.TIMEFRAME_M1, 0, M1_COUNT))
        h4 = rates_to_frame(mt5.copy_rates_from_pos(SYMBOL, mt5.TIMEFRAME_H4, 0, H4_COUNT))
    finally:
        mt5.shutdown()

    print(f"XAUUSD M1 - {len(m1):,} candles ({m1.index[0]} -> {m1.index[-1]})")
    print(f"XAUUSD H4 - {len(h4):,} candles ({h4.index[0]} -> {h4.index[-1]})")

    config = BacktestConfig(
        initial_balance=3_000.0,
        spread_pips=2.0,
        slippage_pips=0.5,
        pip_size=0.10,
        pip_value_per_lot=10.0,
        risk_per_trade_pct=0.25,
        lot_step=0.01,
        volume_min=0.01,
        volume_max=100.0,
        allow_multiple_open=False,
        close_open_trade_at_end=True,
    )

    strategy = Gold1MTFBacktest(h4, **strategy_kwargs)
    engine = BacktestEngine(config)

    started = time.perf_counter()
    result = engine.run(m1, strategy, SYMBOL)
    elapsed = time.perf_counter() - started

    trades = result["trades"]
    report = compute_performance(trades, result["equity_curve"])
    exit_counts = trades["exit_reason"].value_counts().to_dict() if len(trades) else {}

    print(f"\nElapsed: {elapsed:.1f}s")
    print(f"\n--- gold_1 full-history backtest ---")
    print(f"Trades       : {report.n_trades}")
    print(f"Win Rate     : {report.win_rate * 100:.2f}%")
    print(f"Profit Factor: {report.profit_factor}")
    print(f"Expectancy   : ${report.expectancy:.2f}")
    print(f"Max Drawdown : {report.max_drawdown_pct:.2f}%")
    print(f"Total Return : {report.total_return_pct:.2f}%")
    print(f"Sharpe       : {report.sharpe_ratio}")
    print(f"Consistency  : {report.consistency_score}")
    print(f"Exit reasons : {exit_counts}")
    print(f"Passes gate  : {report.passes_thresholds()}")

    if len(trades):
        if strategy_kwargs.get("long_zone_touch_limit") is not None:
            suffix = "_long_only_first_touch"
        elif strategy_kwargs.get("allow_long") is False:
            suffix = "_short_only"
        elif strategy_kwargs.get("allow_short") is False:
            suffix = "_long_only"
        else:
            suffix = ""
        out_path = Path(__file__).resolve().parent / f"gold_1_backtest_trades{suffix}.csv"
        trades.to_csv(out_path)
        print(f"\nTrades written to {out_path}")


if __name__ == "__main__":
    main()
