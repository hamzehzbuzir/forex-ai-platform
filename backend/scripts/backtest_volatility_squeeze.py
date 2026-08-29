"""Backtest volatility_squeeze_breakout against real M15 history, using
the shared BacktestEngine/compute_performance pipeline. Read-only MT5
history only - no order_check/order_send.

Written 2026-08-26 to verify the squeeze_recency_bars fix (see
ai_trading_engine/strategies/breakout.py's was_squeezed comment):
production data showed this already-approved strategy logged zero
live trades in 7+ days. Plain generate_signal (no MTF context needed),
same simple single-timeframe pattern as backtest_quick_scalp.py.

Usage:
  python scripts/backtest_volatility_squeeze.py                 # all default symbols
  python scripts/backtest_volatility_squeeze.py --symbol=EURUSD  # one symbol only
  python scripts/backtest_volatility_squeeze.py --old-behavior   # squeeze_recency_bars=1, for comparison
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
from ai_trading_engine.strategies.breakout import VolatilitySqueezeBreakout

DEFAULT_SYMBOLS = ["XAUUSD", "EURUSD", "GBPUSD", "USDJPY", "AUDUSD"]
M15_COUNT = 40_000  # ~14 months of M15 candles

PIP_SIZE = {"XAUUSD": 0.10, "USDJPY": 0.01}
DEFAULT_PIP_SIZE = 0.0001


def rates_to_frame(rates) -> pd.DataFrame:
    frame = pd.DataFrame(rates)
    frame["timestamp"] = pd.to_datetime(frame["time"], unit="s", utc=True)
    return frame.set_index("timestamp").sort_index()


def run_one(symbol: str, strategy_kwargs: dict, suffix: str = "") -> None:
    if not mt5.initialize():
        raise RuntimeError(f"MT5 initialize failed: {mt5.last_error()}")
    try:
        mt5.symbol_select(symbol, True)
        m15 = rates_to_frame(mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_M15, 0, M15_COUNT))
    finally:
        mt5.shutdown()

    if m15 is None or len(m15) == 0:
        print(f"\n=== {symbol}: NO DATA ===")
        return

    print(f"\n{symbol} M15 - {len(m15):,} candles ({m15.index[0]} -> {m15.index[-1]})")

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

    strategy = VolatilitySqueezeBreakout(**strategy_kwargs)
    engine = BacktestEngine(config)

    started = time.perf_counter()
    result = engine.run(m15, strategy, symbol)
    elapsed = time.perf_counter() - started

    trades = result["trades"]
    report = compute_performance(trades, result["equity_curve"])
    exit_counts = trades["exit_reason"].value_counts().to_dict() if len(trades) else {}

    print(f"Elapsed: {elapsed:.1f}s")
    print(f"--- volatility_squeeze_breakout on {symbol} ---")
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
        out_path = Path(__file__).resolve().parent / f"volatility_squeeze_backtest_trades_{symbol}{suffix}.csv"
        trades.to_csv(out_path)
        print(f"Trades written to {out_path}")


def main():
    symbols = DEFAULT_SYMBOLS
    for arg in sys.argv[1:]:
        if arg.startswith("--symbol="):
            symbols = [arg.split("=", 1)[1]]

    strategy_kwargs: dict = {}
    suffix = ""
    if "--old-behavior" in sys.argv:
        strategy_kwargs["squeeze_recency_bars"] = 1
        suffix = "_old_behavior"

    for symbol in symbols:
        run_one(symbol, strategy_kwargs, suffix=suffix)


if __name__ == "__main__":
    main()
