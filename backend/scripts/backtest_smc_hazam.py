"""Backtest smc_hazam against real M1 history (with H4 structure
context) across multiple symbols, using the shared BacktestEngine/
compute_performance pipeline. Read-only MT5 history only - no
order_check/order_send.

Same MTF adapter pattern as backtest_gold_1.py's Gold1MTFBacktest
(bounded M1 tail + no-lookahead H4 slice) - see that file's module
docstring for why. smc_hazam has no symbol restriction (unlike gold_1),
so this script loops over multiple real symbols instead of hardcoding
XAUUSD, per the account owner's explicit request to test this course's
material broadly rather than assume it's gold-specific.

Usage:
  python scripts/backtest_smc_hazam.py                 # all default symbols
  python scripts/backtest_smc_hazam.py --symbol=USDJPY  # one symbol only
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
from ai_trading_engine.strategies.smc_hazam import SMCHazamCandle

DEFAULT_SYMBOLS = ["XAUUSD", "USDJPY", "EURUSD", "GBPUSD", "AUDUSD"]
M1_COUNT = 400_000  # ~14 months, matches backtest_gold_1.py's sample
H4_COUNT = 3_000
M1_TAIL_WINDOW = 220
MIN_H4_CONTEXT_BARS = 70

# Pip conventions differ per symbol - JPY pairs quote 2 decimals, gold
# quotes with a $0.10-equivalent "pip" already used by backtest_gold_1.py,
# everything else is the standard 4-decimal FX pip.
PIP_SIZE = {"XAUUSD": 0.10, "USDJPY": 0.01}
DEFAULT_PIP_SIZE = 0.0001


def rates_to_frame(rates) -> pd.DataFrame:
    frame = pd.DataFrame(rates)
    frame["timestamp"] = pd.to_datetime(frame["time"], unit="s", utc=True)
    return frame.set_index("timestamp").sort_index()


class SMCHazamMTFBacktest(Strategy):
    """BacktestEngine-compatible adapter: bounded M1 tail + no-lookahead H4 slice."""

    def __init__(self, h4: pd.DataFrame, **strategy_kwargs):
        self.base = SMCHazamCandle(**strategy_kwargs)
        self.name = self.base.name
        self.suitable_regimes = self.base.suitable_regimes
        self.min_bars_required = self.base.min_bars_required
        self.h4 = h4.sort_index()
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


def run_one(symbol: str, strategy_kwargs: dict) -> None:
    if not mt5.initialize():
        raise RuntimeError(f"MT5 initialize failed: {mt5.last_error()}")
    try:
        mt5.symbol_select(symbol, True)
        m1 = rates_to_frame(mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_M1, 0, M1_COUNT))
        h4 = rates_to_frame(mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_H4, 0, H4_COUNT))
    finally:
        mt5.shutdown()

    if m1 is None or len(m1) == 0 or h4 is None or len(h4) == 0:
        print(f"\n=== {symbol}: NO DATA (symbol not available on this account) ===")
        return

    print(f"\n{symbol} M1 - {len(m1):,} candles ({m1.index[0]} -> {m1.index[-1]})")
    print(f"{symbol} H4 - {len(h4):,} candles ({h4.index[0]} -> {h4.index[-1]})")

    pip_size = PIP_SIZE.get(symbol, DEFAULT_PIP_SIZE)
    config = BacktestConfig(
        initial_balance=3_000.0,
        spread_pips=2.0,
        slippage_pips=0.5,
        pip_size=pip_size,
        pip_value_per_lot=10.0,
        risk_per_trade_pct=0.25,
        lot_step=0.01,
        volume_min=0.01,
        volume_max=100.0,
        allow_multiple_open=False,
        close_open_trade_at_end=True,
    )

    strategy = SMCHazamMTFBacktest(h4, **strategy_kwargs)
    engine = BacktestEngine(config)

    started = time.perf_counter()
    result = engine.run(m1, strategy, symbol)
    elapsed = time.perf_counter() - started

    trades = result["trades"]
    report = compute_performance(trades, result["equity_curve"])
    exit_counts = trades["exit_reason"].value_counts().to_dict() if len(trades) else {}

    print(f"Elapsed: {elapsed:.1f}s")
    print(f"--- smc_hazam on {symbol} ---")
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
        out_path = Path(__file__).resolve().parent / f"smc_hazam_backtest_trades_{symbol}.csv"
        trades.to_csv(out_path)
        print(f"Trades written to {out_path}")


def main():
    symbols = DEFAULT_SYMBOLS
    for arg in sys.argv[1:]:
        if arg.startswith("--symbol="):
            symbols = [arg.split("=", 1)[1]]

    strategy_kwargs: dict = {}

    for symbol in symbols:
        run_one(symbol, strategy_kwargs)


if __name__ == "__main__":
    main()
