"""Backtest fx_overreaction_fade against real H1 history, per symbol and
combined, through the shared BacktestEngine/compute_performance pipeline.
Read-only MT5 history only - no order_check/order_send.

Live parity: the runner hands every strategy its last PRIMARY_CANDLES
(320) closed candles, so the strategy is wrapped to see exactly that
window here too. That is also what keeps this run fast - BacktestEngine
passes a growing slice every step, and recomputing rolling indicators
over 60k rows per step would be O(n^2).

Usage:
  python scripts/backtest_overreaction_fade.py                 # all symbols, full history
  python scripts/backtest_overreaction_fade.py --symbol=EURUSD
  python scripts/backtest_overreaction_fade.py --bars=30000    # ~4.5 years of H1
  python scripts/backtest_overreaction_fade.py --oos-from=2024-01-01
  python scripts/backtest_overreaction_fade.py --threshold=2.0 --rr=1.5 --stop-mult=1.5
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
from ai_trading_engine.strategies.overreaction_fade import FxOverreactionFade

DEFAULT_SYMBOLS = [
    "EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCAD", "USDCHF", "NZDUSD",
    "XAUUSD", "GBPAUD", "AUDJPY",
]
H1_COUNT = 60_000  # back to 2017 on this broker; override with --bars=
LIVE_WINDOW = 320  # ai_demo_learning_runner.PRIMARY_CANDLES

# Read off this account's MT5 terminal 2026-09-14 (points/10 = pips):
# majors 0.0-0.2 pips, USDJPY 0.3, XAUUSD 4.1. Rounded up, never down.
SPREAD_PIPS = {"XAUUSD": 4.5, "USDJPY": 0.5, "AUDJPY": 1.0, "GBPAUD": 1.5}
DEFAULT_SPREAD_PIPS = 0.5


def pip_size_for(symbol: str) -> float:
    if symbol.upper().endswith("JPY"):
        return 0.01
    if symbol.upper().startswith("XAU"):
        return 0.10
    return 0.0001


def rates_to_frame(rates) -> pd.DataFrame:
    frame = pd.DataFrame(rates)
    frame["timestamp"] = pd.to_datetime(frame["time"], unit="s", utc=True)
    return frame.set_index("timestamp").sort_index()


class LiveWindow(Strategy):
    def __init__(self, base: Strategy, window: int = LIVE_WINDOW):
        self.base = base
        self.name = base.name
        self.suitable_regimes = base.suitable_regimes
        self.min_bars_required = base.min_bars_required
        self.window = window

    def generate_signal(self, df: pd.DataFrame, symbol: str):
        return self.base.generate_signal(df.tail(self.window), symbol)


def funnel(h1: pd.DataFrame, strategy: FxOverreactionFade) -> dict[str, int]:
    """Vectorised count of each entry condition, so a 0-trade result can
    be traced to the stage that killed it instead of guessed at."""
    close, high, low = h1["close"], h1["high"], h1["low"]
    day_move = close - close.shift(strategy.day_bars)
    adr = (high.rolling(strategy.day_bars).max() - low.rolling(strategy.day_bars).min()).rolling(strategy.adr_bars).mean()
    extreme = day_move.abs() >= strategy.threshold_adr * adr
    first_cross = extreme & ~extreme.shift(1, fill_value=False)
    return {
        "bars": int(len(h1)),
        "extreme_bars": int(extreme.sum()),
        "first_crossings": int(first_cross.sum()),
    }


def run_one(symbol: str, strategy_kwargs: dict, oos_from: pd.Timestamp | None) -> pd.DataFrame:
    if not mt5.initialize():
        raise RuntimeError(f"MT5 initialize failed: {mt5.last_error()}")
    try:
        mt5.symbol_select(symbol, True)
        rates = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_H1, 0, H1_COUNT)
    finally:
        mt5.shutdown()
    if rates is None or len(rates) == 0:
        print(f"\n=== {symbol}: NO DATA ===")
        return pd.DataFrame()
    h1 = rates_to_frame(rates)

    base = FxOverreactionFade(**strategy_kwargs)
    print(f"\n{symbol} H1 - {len(h1):,} candles ({h1.index[0]} -> {h1.index[-1]})")
    print(f"funnel: {funnel(h1, base)}")

    config = BacktestConfig(
        initial_balance=3_000.0,
        spread_pips=SPREAD_PIPS.get(symbol, DEFAULT_SPREAD_PIPS),
        slippage_pips=0.3,
        pip_size=pip_size_for(symbol),
        pip_value_per_lot=10.0,
        risk_per_trade_pct=0.25,
        lot_step=0.01,
        volume_min=0.01,
        volume_max=100.0,
        allow_multiple_open=False,
        close_open_trade_at_end=True,
    )
    started = time.perf_counter()
    result = BacktestEngine(config).run(h1, LiveWindow(base), symbol, trade_start_time=oos_from)
    elapsed = time.perf_counter() - started

    trades = result["trades"]
    report = compute_performance(trades, result["equity_curve"])
    exit_counts = trades["exit_reason"].value_counts().to_dict() if len(trades) else {}
    print(f"Elapsed: {elapsed:.1f}s")
    print(f"--- fx_overreaction_fade on {symbol} ---")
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
        by_dir = trades.groupby("direction")["pnl"].agg(["count", "sum"])
        print(f"By direction :\n{by_dir}")
    return trades


def main():
    symbols = DEFAULT_SYMBOLS
    strategy_kwargs: dict = {}
    oos_from = None
    suffix = ""
    for arg in sys.argv[1:]:
        if arg.startswith("--symbol="):
            symbols = [arg.split("=", 1)[1]]
        elif arg.startswith("--bars="):
            global H1_COUNT
            H1_COUNT = int(arg.split("=", 1)[1])
        elif arg.startswith("--oos-from="):
            oos_from = pd.Timestamp(arg.split("=", 1)[1], tz="UTC")
            suffix += "_oos"
        elif arg.startswith("--threshold="):
            strategy_kwargs["threshold_adr"] = float(arg.split("=", 1)[1])
            suffix += f"_thr{arg.split('=', 1)[1]}".replace(".", "")
        elif arg.startswith("--rr="):
            strategy_kwargs["reward_risk"] = float(arg.split("=", 1)[1])
            suffix += f"_rr{arg.split('=', 1)[1]}".replace(".", "")
        elif arg.startswith("--stop-mult="):
            strategy_kwargs["atr_stop_mult"] = float(arg.split("=", 1)[1])
            suffix += f"_stop{arg.split('=', 1)[1]}".replace(".", "")
        elif arg.startswith("--tolerance="):
            strategy_kwargs["extreme_tolerance_atr"] = float(arg.split("=", 1)[1])
            suffix += f"_tol{arg.split('=', 1)[1]}".replace(".", "")

    print(f"fx_overreaction_fade | kwargs={strategy_kwargs or 'defaults'} | oos_from={oos_from}")
    all_trades = []
    for symbol in symbols:
        trades = run_one(symbol, strategy_kwargs, oos_from)
        if len(trades):
            all_trades.append(trades)

    if not all_trades:
        print("\nNo trades on any symbol.")
        return
    combined = pd.concat(all_trades)
    wins = combined[combined["pnl"] > 0]["pnl"].sum()
    losses = -combined[combined["pnl"] <= 0]["pnl"].sum()
    print("\n================ COMBINED ================")
    print(f"Trades       : {len(combined)}")
    print(f"Win Rate     : {(combined['pnl'] > 0).mean() * 100:.2f}%")
    print(f"Profit Factor: {wins / losses if losses > 0 else float('inf'):.3f}")
    print(f"Net P&L      : ${combined['pnl'].sum():.2f}")
    per_symbol = combined.groupby("symbol")["pnl"].agg(["count", "sum"]).sort_values("sum", ascending=False)
    print(f"Per symbol   :\n{per_symbol}")
    out_path = Path(__file__).resolve().parent / f"overreaction_fade_backtest_trades{suffix}.csv"
    combined.to_csv(out_path)
    print(f"\nTrades written to {out_path}")


if __name__ == "__main__":
    main()
