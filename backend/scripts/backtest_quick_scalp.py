"""Backtest quick_scalp against real M5 history, using the shared
BacktestEngine/compute_performance pipeline. Read-only MT5 history
only - no order_check/order_send.

Unlike gold_1/gold_2/smc_hazam, quick_scalp needs no higher-timeframe
context (plain generate_signal, same pattern as macd_momentum) and
trades M5 directly rather than M1, so no MTF adapter or bounded-tail
trick is needed here - BacktestEngine.run() can take the M5 frame
directly. Also means far fewer bars for the same calendar period
(~80k M5 bars vs 400k M1 bars for 14 months), so this should run much
faster than the M1-based backtests in this repo.

Usage:
  python scripts/backtest_quick_scalp.py                 # all default symbols
  python scripts/backtest_quick_scalp.py --symbol=USDJPY  # one symbol only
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
from ai_trading_engine.strategies.quick_scalp import QuickScalp

DEFAULT_SYMBOLS = ["XAUUSD", "EURUSD", "GBPUSD", "USDJPY", "AUDUSD"]
M5_COUNT = 120_000  # ~14 months of M5 candles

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
        m5 = rates_to_frame(mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_M5, 0, M5_COUNT))
    finally:
        mt5.shutdown()

    if m5 is None or len(m5) == 0:
        print(f"\n=== {symbol}: NO DATA ===")
        return

    print(f"\n{symbol} M5 - {len(m5):,} candles ({m5.index[0]} -> {m5.index[-1]})")

    pip_size = PIP_SIZE.get(symbol, DEFAULT_PIP_SIZE)
    config = BacktestConfig(
        initial_balance=3_000.0,
        spread_pips=2.0,
        slippage_pips=0.5,
        pip_size=pip_size,
        pip_value_per_lot=10.0,
        risk_per_trade_pct=0.1,  # smaller per-trade risk - this strategy trades much more often
        lot_step=0.01,
        volume_min=0.01,
        volume_max=100.0,
        allow_multiple_open=False,
        close_open_trade_at_end=True,
    )

    strategy = QuickScalp(**strategy_kwargs)
    engine = BacktestEngine(config)

    started = time.perf_counter()
    result = engine.run(m5, strategy, symbol)
    elapsed = time.perf_counter() - started

    trades = result["trades"]
    report = compute_performance(trades, result["equity_curve"])
    exit_counts = trades["exit_reason"].value_counts().to_dict() if len(trades) else {}

    print(f"Elapsed: {elapsed:.1f}s")
    print(f"--- quick_scalp on {symbol} ---")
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
        out_path = Path(__file__).resolve().parent / f"quick_scalp_backtest_trades_{symbol}{suffix}.csv"
        trades.to_csv(out_path)
        print(f"Trades written to {out_path}")


def main():
    symbols = DEFAULT_SYMBOLS
    for arg in sys.argv[1:]:
        if arg.startswith("--symbol="):
            symbols = [arg.split("=", 1)[1]]

    strategy_kwargs: dict = {}
    if "--session-filter" in sys.argv:
        # Diagnosed 2026-08-26 from the unfiltered XAUUSD result (3176
        # trades, 43.95% WR, PF 0.926, -22.60% return): win rate is
        # only 1.5 points under the 45.45% breakeven for the configured
        # 1.2:1 R:R (avg win $6.08 vs avg loss $5.15 - matches config,
        # so exits aren't the issue), and RSI-cross magnitude showed no
        # win/loss separation at all (near-identical distributions) -
        # no other filter found in the trade data. gold_1's own course
        # found London/NY sessions matter; this strategy currently has
        # no session filter at all - testing it here as the next real
        # single-variable lever.
        strategy_kwargs["require_high_liquidity_session"] = True

    if "--wider-target" in sys.argv:
        # Diagnosed 2026-08-26: the session filter didn't help (WR
        # actually dipped to 43.20%, PF to 0.896) - direction and RSI
        # magnitude showed no separation either. But win rate (~44%) is
        # only ~1.5pts under the 45.45% breakeven for 1.2:1 R:R, and
        # breakeven drops to 40% at 1.5:1 - math suggests this could
        # cross into profitable territory without any other change.
        strategy_kwargs["reward_risk"] = 1.5

    suffix = ""
    if "--session-filter" in sys.argv:
        suffix += "_session_filter"
    if "--wider-target" in sys.argv:
        suffix += "_wider_target"
    for symbol in symbols:
        run_one(symbol, strategy_kwargs, suffix=suffix)


if __name__ == "__main__":
    main()
