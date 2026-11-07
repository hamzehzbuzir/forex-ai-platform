"""Strategies transcribed from public trading videos, for video_strategy_lab.py.

Every class names its source video and states each interpretation made where
the video was ambiguous. Rules are copied, never tuned: a strategy that
fails is reported as failing, not adjusted until it passes.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from video_strategy_lab import Order, Strategy

# --------------------------------------------------------------------------- indicators


def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False).mean()


def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n).mean()


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    prev = df["close"].shift(1)
    tr = pd.concat([df["high"] - df["low"], (df["high"] - prev).abs(), (df["low"] - prev).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()  # Wilder


def rsi(s: pd.Series, n: int = 14) -> pd.Series:
    d = s.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = up / dn.replace(0, np.nan)
    return 100 - 100 / (1 + rs)


# --------------------------------------------------------------------------- sanity


class SanityRandom(Strategy):
    """Not from a video: a deterministic coin-flip entry with a 1 ATR stop and
    1 ATR target, on H4. With no edge it must lose roughly the costs - a PF
    clearly above 1 here would mean the lab itself is biased."""

    name = "sanity_random"
    timeframe = "H4"
    source = "control (no edge by construction)"

    def prepare(self, bars):
        bars["atr"] = atr(bars, 14)
        idx = np.arange(len(bars))
        bars["coin"] = ((idx * 2654435761) % 2**32) / 2**32
        return bars

    def entry(self, bars, i):
        c = bars["coin"].iat[i]
        if c > 0.1:  # trade ~10% of bars
            return None
        a = bars["atr"].iat[i]
        px = bars["close"].iat[i]
        d = 1 if c < 0.05 else -1
        return Order(d, px - d * a, px + d * a)


REGISTRY: dict[str, type[Strategy]] = {
    "sanity_random": SanityRandom,
}
