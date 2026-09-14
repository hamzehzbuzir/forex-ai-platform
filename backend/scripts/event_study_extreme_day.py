"""Event study: what does price do in the 24/48 H1 bars AFTER an extreme
one-day move? Run this BEFORE building any strategy on that premise.

Built 2026-09-14 to check fx_overreaction_fade's foundation after its
backtest failed. No stops, no targets - just the conditional forward
return the papers (Larson & Madura 2001; Parikakis & Syriopoulos 2008)
claim exists, signed so that a POSITIVE number means the move CONTINUED
and a negative one means it REVERSED. Reported per half of the sample so
a pattern has to hold in 2017-21 AND 2022-26 to count. Verdict on this
broker's data: neither reversal nor continuation survives the split.

Usage:
  python scripts/event_study_extreme_day.py
  python scripts/event_study_extreme_day.py --symbol=EURUSD
"""

from __future__ import annotations

import sys

import MetaTrader5 as mt5
import numpy as np
import pandas as pd

SYMBOLS = ["EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCAD", "USDCHF", "NZDUSD", "XAUUSD", "GBPAUD", "AUDJPY"]
BARS = 60_000
DAY = 24
ADR_BARS = 240
HALVES = {"A:2017-2021": ("2017-01-01", "2021-12-31"), "B:2022-2026": ("2022-01-01", "2026-12-31")}


def frame(symbol: str) -> pd.DataFrame:
    mt5.symbol_select(symbol, True)
    rates = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_H1, 0, BARS)
    if rates is None or len(rates) == 0:
        rates = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_H1, 0, BARS)
    f = pd.DataFrame(rates)
    f["timestamp"] = pd.to_datetime(f["time"], unit="s", utc=True)
    return f.set_index("timestamp").sort_index()


def events(h1: pd.DataFrame, k: float, fresh_only: bool) -> dict[int, pd.Series]:
    c, h, l = h1["close"], h1["high"], h1["low"]
    move = c - c.shift(DAY)
    adr = (h.rolling(DAY).max() - l.rolling(DAY).min()).rolling(ADR_BARS).mean()
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1 / 14, adjust=False).mean()
    extreme = move.abs() >= k * adr
    first = extreme & ~extreme.shift(1, fill_value=False)
    sign = np.sign(move)
    at_high = (h.rolling(DAY).max() - c) <= 0.25 * atr
    at_low = (c - l.rolling(DAY).min()) <= 0.25 * atr
    fresh = pd.Series(np.where(sign > 0, at_high, at_low), index=h1.index)
    mask = first & (fresh if fresh_only else True)
    return {
        horizon: (sign * (c.shift(-horizon) - c) / c * 1e4)[mask].dropna()
        for horizon in (24, 48)
    }


def main() -> None:
    symbols = SYMBOLS
    for arg in sys.argv[1:]:
        if arg.startswith("--symbol="):
            symbols = [arg.split("=", 1)[1]]

    if not mt5.initialize():
        raise RuntimeError(f"MT5 initialize failed: {mt5.last_error()}")
    rows = []
    try:
        for symbol in symbols:
            h1 = frame(symbol)
            for k in (1.5, 2.0, 2.5):
                for fresh_only in (False, True):
                    for horizon, series in events(h1, k, fresh_only).items():
                        for half, (start, end) in HALVES.items():
                            sel = series[(series.index >= pd.Timestamp(start, tz="UTC"))
                                         & (series.index <= pd.Timestamp(end, tz="UTC"))]
                            if len(sel) < 3:
                                continue
                            t_stat = sel.mean() / (sel.std(ddof=1) / np.sqrt(len(sel)))
                            rows.append(dict(symbol=symbol, k=k, fresh=fresh_only, h=horizon, half=half,
                                             n=len(sel), cont_bps=round(sel.mean(), 1),
                                             pct_cont=round((sel > 0).mean() * 100, 1), t=round(t_stat, 2)))
    finally:
        mt5.shutdown()

    df = pd.DataFrame(rows)
    pd.set_option("display.width", 220, "display.max_rows", 1000)

    def pooled(x: pd.DataFrame) -> pd.Series:
        return pd.Series({"n": x.n.sum(), "cont_bps": np.average(x.cont_bps, weights=x.n),
                          "pct_cont": np.average(x.pct_cont, weights=x.n)})

    print("=== POOLED across symbols, by half (+ = continuation, - = reversal) ===")
    print(df.groupby(["k", "fresh", "h", "half"])[["n", "cont_bps", "pct_cont"]].apply(pooled).round(1).to_string())
    print("\n=== per symbol ===")
    print(df.sort_values(["symbol", "k", "fresh", "h", "half"]).to_string(index=False))


if __name__ == "__main__":
    main()
