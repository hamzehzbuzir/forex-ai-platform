"""Backtest for fx_ema_rsi_atr_scalper against real MT5 broker history.

Read-only: only fetches historical candles (mt5.copy_rates_from_pos).
NO DATABASE CHANGE. NO ORDER_CHECK. NO ORDER_SEND. NO TRADE.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import MetaTrader5 as mt5
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ai_trading_engine.backtest.engine import BacktestConfig, BacktestEngine
from ai_trading_engine.backtest.metrics import compute_performance
from ai_trading_engine.strategies.fx_scalper import FxEmaRsiAtrScalper

SYMBOLS = ["EURUSD", "GBPUSD", "USDJPY", "AUDUSD"]
PRIMARY_COUNT = 6_000
TIMEFRAME = mt5.TIMEFRAME_M5
SKIP_OOS = True  # fast first pass; rerun with OOS once a symbol looks promising

PIP_SIZE = {"USDJPY": 0.01}
DEFAULT_PIP_SIZE = 0.0001
DEFAULT_PIP_VALUE_PER_LOT = 10.0

TERMINAL_PATH = os.getenv(
    "MT5_TERMINAL_PATH",
    r"C:\Program Files\MetaTrader 5\terminal64.exe",
)


def rates_to_frame(rates) -> pd.DataFrame:
    frame = pd.DataFrame(rates)
    if frame.empty:
        raise RuntimeError("MT5 returned no historical candles.")
    frame["timestamp"] = pd.to_datetime(frame["time"], unit="s", utc=True)
    frame["volume"] = frame["tick_volume"].astype(float)
    frame = frame.set_index("timestamp").sort_index()
    return frame[["open", "high", "low", "close", "volume"]].astype(float)


def load_history(symbol: str) -> pd.DataFrame:
    if not mt5.symbol_select(symbol, True):
        raise RuntimeError(f"Could not select {symbol}: {mt5.last_error()}")
    rates = mt5.copy_rates_from_pos(symbol, TIMEFRAME, 1, PRIMARY_COUNT)
    if rates is None:
        raise RuntimeError(f"Could not read {symbol} M5 history: {mt5.last_error()}")
    frame = rates_to_frame(rates)
    if len(frame) < PRIMARY_COUNT * 0.5:
        raise RuntimeError(
            f"MT5 only returned {len(frame):,} candles for {symbol}; expected ~{PRIMARY_COUNT:,}."
        )
    return frame


def run_one(symbol: str, df: pd.DataFrame, label: str, trade_start_time=None) -> dict:
    strategy = FxEmaRsiAtrScalper()

    pip_size = PIP_SIZE.get(symbol, DEFAULT_PIP_SIZE)
    if symbol in PIP_SIZE:
        last_price = float(df["close"].iloc[-1])
        pip_value_per_lot = (100_000 * pip_size) / last_price
    else:
        pip_value_per_lot = DEFAULT_PIP_VALUE_PER_LOT

    config = BacktestConfig(
        initial_balance=3_000.0,
        spread_pips=1.2,
        slippage_pips=0.3,
        pip_size=pip_size,
        pip_value_per_lot=pip_value_per_lot,
        risk_per_trade_pct=0.25,
        lot_step=0.01,
        volume_min=0.01,
        volume_max=100.0,
        allow_multiple_open=False,
        close_open_trade_at_end=True,
    )

    engine = BacktestEngine(config)
    result = engine.run(df, strategy, symbol, trade_start_time=trade_start_time)
    trades = result["trades"]
    report = compute_performance(trades, result["equity_curve"])
    label_symbol = f"{symbol} [{label}]"

    passed, failures = report.passes_thresholds(
        min_trades=30, min_win_rate=0.0, min_profit_factor=1.20,
        max_dd_pct=20.0, min_sharpe=0.50, min_consistency=0.50,
    )
    if report.expectancy <= 0.0:
        passed = False
        failures.append(f"expectancy is not positive ({report.expectancy})")
    if report.total_return_pct <= 0.0:
        passed = False
        failures.append(f"total return is not positive ({report.total_return_pct}%)")

    exit_counts = trades["exit_reason"].value_counts().to_dict() if len(trades) else {}

    print("")
    print("=" * 60)
    print(f" {label_symbol} M5 - {len(df):,} candles")
    print("=" * 60)
    print(f"Period              : {df.index[0].isoformat()} -> {df.index[-1].isoformat()}")
    print(f"Trades              : {report.n_trades}")
    print(f"Win Rate            : {report.win_rate * 100:.2f}%")
    print(f"Profit Factor       : {report.profit_factor}")
    print(f"Expectancy / trade  : ${report.expectancy:.2f}")
    print(f"Avg R:R             : {report.avg_risk_reward}")
    print(f"Max Drawdown        : {report.max_drawdown_pct:.2f}%")
    print(f"Sharpe Ratio        : {report.sharpe_ratio}")
    print(f"Consistency         : {report.consistency_score * 100:.1f}%")
    print(f"Total Return        : {report.total_return_pct:.2f}%")
    print(f"Final Balance       : ${result['final_balance']:.2f}")
    print(f"TP / SL / EOT exits : {exit_counts.get('take_profit', 0)} / "
          f"{exit_counts.get('stop_loss', 0)} / {exit_counts.get('end_of_test', 0)}")
    print(f"Result              : {'PASS' if passed else 'FAIL'}")
    if not passed:
        for reason in failures:
            print(f"  - {reason}")

    return {
        "symbol": label_symbol, "candles": len(df),
        "from": df.index[0].isoformat(), "to": df.index[-1].isoformat(),
        "performance": report.to_dict(), "final_balance": float(result["final_balance"]),
        "pass": bool(passed), "failures": failures,
    }


def main():
    started = time.perf_counter()
    print("\nConnecting to MT5 read-only history...")
    if not mt5.initialize(path=TERMINAL_PATH):
        code, message = mt5.last_error()
        raise RuntimeError(f"MT5 initialize failed: {code} - {message}")

    try:
        account = mt5.account_info()
        print(f"Active MT5 account : ****{str(account.login)[-4:]}")
        print(f"MT5 server         : {account.server}")

        summaries = []
        for symbol in SYMBOLS:
            df = load_history(symbol)
            summaries.append(run_one(symbol, df, label="full period"))
            if not SKIP_OOS:
                cutoff = df.index[int(len(df) * 0.7)]
                summaries.append(
                    run_one(symbol, df, label="out-of-sample last 30%", trade_start_time=cutoff)
                )
    finally:
        mt5.shutdown()

    out_dir = Path(__file__).resolve().parents[1] / "data" / "backtests"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = pd.Timestamp.now(tz="UTC").strftime("%Y%m%d-%H%M%S")
    summary_path = out_dir / f"fx_ema_rsi_atr_scalper_{stamp}_summary.json"
    summary_path.write_text(
        json.dumps({"strategy": "fx_ema_rsi_atr_scalper", "results": summaries}, indent=2, default=str),
        encoding="utf-8",
    )

    print(f"\nRuntime: {time.perf_counter() - started:.1f} seconds")
    print(f"Summary saved: {summary_path}")
    print("\nNO DATABASE CHANGE. NO ORDER_CHECK. NO ORDER_SEND. NO TRADE.")


if __name__ == "__main__":
    main()
