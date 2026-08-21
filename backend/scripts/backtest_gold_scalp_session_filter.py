"""Compare xau_ema_rsi_atr_scalper with/without the new off-session filter,
and check whether the same core EMA/RSI/ATR logic generalizes to other
symbols. Read-only MT5 history only - no orders placed.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import MetaTrader5 as mt5
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.strategies.xau_ema_rsi_atr_scalper import backtest

SYMBOLS = ["XAUUSD", "USDJPY", "AUDUSD", "EURUSD", "GBPUSD"]
COUNT = 20_000
TIMEFRAME = mt5.TIMEFRAME_M5

# backtest()'s `spread` default (0.20) is gold's price scale ($4500-ish
# instrument) - applied as-is to a ~1.1 EURUSD or ~150 USDJPY quote it
# would dwarf every stop/target and produce garbage. ~1.5 pip spread in
# raw price units per symbol instead.
SPREAD_PRICE = {
    "XAUUSD": 0.20,
    "USDJPY": 0.015,
    "AUDUSD": 0.00015,
    "EURUSD": 0.00015,
    "GBPUSD": 0.00015,
}

TERMINAL_PATH = os.getenv(
    "MT5_TERMINAL_PATH",
    r"C:\Program Files\MetaTrader 5\terminal64.exe",
)


def rates_to_frame(rates) -> pd.DataFrame:
    frame = pd.DataFrame(rates)
    frame["timestamp"] = pd.to_datetime(frame["time"], unit="s", utc=True)
    frame = frame.set_index("timestamp").sort_index()
    return frame[["open", "high", "low", "close"]].astype(float)


def report(label: str, result: dict):
    print(f"  {label:<28} trades={result['num_trades']:<5} "
          f"win_rate={result['win_rate']}%  PF={result['profit_factor']}  "
          f"avg_R={result['avg_r_multiple']}  total_pnl=${result['total_pnl']}")


def main():
    if not mt5.initialize(path=TERMINAL_PATH):
        raise RuntimeError(f"MT5 initialize failed: {mt5.last_error()}")

    try:
        account = mt5.account_info()
        print(f"Active MT5 account: ****{str(account.login)[-4:]}  server={account.server}")

        for symbol in SYMBOLS:
            if not mt5.symbol_select(symbol, True):
                print(f"\n{symbol}: could not select, skipping")
                continue
            rates = mt5.copy_rates_from_pos(symbol, TIMEFRAME, 1, COUNT)
            if rates is None or len(rates) < COUNT * 0.5:
                print(f"\n{symbol}: not enough M5 history, skipping")
                continue
            df = rates_to_frame(rates)

            spread = SPREAD_PRICE.get(symbol, 0.00015)
            print(f"\n{symbol} M5 - {len(df):,} candles "
                  f"({df.index[0].date()} -> {df.index[-1].date()}), spread={spread}")
            report("baseline (no session filter)",
                   backtest(df, spread=spread, exclude_off_session=False))
            report("with off-session filter",
                   backtest(df, spread=spread, exclude_off_session=True))
    finally:
        mt5.shutdown()

    print("\nNO DATABASE CHANGE. NO ORDER_CHECK. NO ORDER_SEND. NO TRADE.")


if __name__ == "__main__":
    main()
