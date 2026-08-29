"""Diagnostic (not a backtest): what regime does RegimeClassifier
actually report, historically, on real MT5 data, per symbol and per
timeframe? Used to check whether the regime hard-filter (ai_engine_
adapter.py: a strategy is never even asked for a signal unless the
just-classified regime is in its suitable_regimes) is the real reason
a 1-month backtest without that filter produced ~2500 trades while
real production logged only 6 in 30 days.

Vectorized re-implementation of RegimeClassifier's exact thresholds
(volatile-first priority, same as the real classifier) using
.rolling(lookback).rank(pct=True) instead of an iterative loop, for
speed - mathematically equivalent to "fraction of the trailing
`lookback` values <= the current one" that the real classifier computes.

Usage: python scripts/check_regime_distribution.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import MetaTrader5 as mt5
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ai_trading_engine.indicators.technical import adx, atr, bollinger_bands

ADX_TREND_THRESHOLD = 22.0
VOL_HIGH_PCT = 0.8
VOL_LOW_PCT = 0.2
LOOKBACK = 250

SYMBOLS = ("GBPUSD", "EURUSD", "USDJPY", "AUDUSD", "USDCAD", "USDCHF", "NZDUSD", "XAUUSD")
TIMEFRAMES = {"H1": (mt5.TIMEFRAME_H1, 3000), "M15": (mt5.TIMEFRAME_M15, 3200), "M5": (mt5.TIMEFRAME_M5, 8500)}


def rates_to_frame(rates) -> pd.DataFrame:
    frame = pd.DataFrame(rates)
    frame["timestamp"] = pd.to_datetime(frame["time"], unit="s", utc=True)
    return frame.set_index("timestamp").sort_index()


def classify_series(df: pd.DataFrame) -> pd.Series:
    adx_series = adx(df, 14)
    atr_series = atr(df, 14)
    _, _, _, bandwidth = bollinger_bands(df["close"])

    atr_pct = atr_series.rolling(LOOKBACK).rank(pct=True)

    regime = pd.Series("ranging", index=df.index)
    regime[atr_pct <= VOL_LOW_PCT] = "quiet"
    regime[adx_series >= ADX_TREND_THRESHOLD] = "trending"
    regime[atr_pct >= VOL_HIGH_PCT] = "volatile"  # checked last -> wins ties, matches real priority order
    regime[atr_pct.isna()] = None
    return regime.dropna()


def main():
    if not mt5.initialize():
        raise RuntimeError(f"MT5 initialize failed: {mt5.last_error()}")

    rows = []
    try:
        for symbol in SYMBOLS:
            mt5.symbol_select(symbol, True)
            for tf_name, (tf_const, count) in TIMEFRAMES.items():
                rates = mt5.copy_rates_from_pos(symbol, tf_const, 0, count)
                df = rates_to_frame(rates)
                if len(df) < LOOKBACK + 10:
                    continue
                regimes = classify_series(df)
                counts = regimes.value_counts()
                total = len(regimes)
                row = {"symbol": symbol, "timeframe": tf_name, "total_bars": total}
                for r in ("trending", "volatile", "ranging", "quiet"):
                    row[r] = round(counts.get(r, 0) / total * 100, 1)
                rows.append(row)
                print(f"{symbol:8s} {tf_name:4s}  trending={row['trending']:5.1f}%  "
                      f"volatile={row['volatile']:5.1f}%  ranging={row['ranging']:5.1f}%  "
                      f"quiet={row['quiet']:5.1f}%  (n={total})")
    finally:
        mt5.shutdown()

    df_out = pd.DataFrame(rows)
    out_path = Path(__file__).resolve().parent / "regime_distribution.csv"
    df_out.to_csv(out_path, index=False)

    print("\n--- Average regime share across all symbols, per timeframe ---")
    print(df_out.groupby("timeframe")[["trending", "volatile", "ranging", "quiet"]].mean().round(1).to_string())
    print(f"\nWritten to {out_path}")


if __name__ == "__main__":
    main()
