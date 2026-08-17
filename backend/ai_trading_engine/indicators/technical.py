"""
Technical indicator library.

All functions take/return pandas Series or DataFrames and are pure
(no side effects, no lookahead bias) so they are safe to use in both
backtesting and live inference.

OHLC dataframe convention used throughout the whole engine:
    columns = ['open', 'high', 'low', 'close', 'volume']
    index   = DatetimeIndex (UTC)
"""

from __future__ import annotations
import functools
import numpy as np
import pandas as pd


# ==================================================
# Per-scan-cycle indicator memoization.
#
# Multiple strategies are frequently scheduled against the same
# primary timeframe and therefore receive the exact same candle
# batch object within one runner scan (see scan_symbol() in
# ai_demo_learning_runner.py). Several of them call the same
# indicator with the same period (e.g. atr(df, 14)). This cache
# avoids recomputing identical pure-function results within that
# single scan.
#
# Keyed on id(series_or_df): safe only as long as the source object is
# kept alive for the lifetime of its cache entry. id() is merely a memory
# address - once an object is garbage-collected, Python is free to reuse
# that address for something unrelated, which would otherwise let a stale
# cache entry match a completely different series (silently returning the
# wrong indicator values). _INDICATOR_CACHE_KEEPALIVE holds a strong
# reference to each keyed object precisely to prevent that reuse.
# Values are never mutated after being cached, and callers only ever
# read the returned Series/DataFrame - never mutate in place.
# ==================================================

_INDICATOR_CACHE: dict[tuple, object] = {}
_INDICATOR_CACHE_KEEPALIVE: dict[int, object] = {}


def clear_indicator_cache() -> None:
    """Call once at the start of each symbol scan to bound cache lifetime."""
    _INDICATOR_CACHE.clear()
    _INDICATOR_CACHE_KEEPALIVE.clear()


def _memoize(func):
    @functools.wraps(func)
    def wrapper(data, *args, **kwargs):
        key = (
            func.__name__,
            id(data),
            len(data),
            args,
            tuple(sorted(kwargs.items())),
        )
        if key in _INDICATOR_CACHE:
            return _INDICATOR_CACHE[key]
        result = func(data, *args, **kwargs)
        _INDICATOR_CACHE[key] = result
        _INDICATOR_CACHE_KEEPALIVE[id(data)] = data
        return result

    return wrapper


def sma(series: pd.Series, period: int) -> pd.Series:
    return series.rolling(period, min_periods=period).mean()


@_memoize
def ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=period, adjust=False, min_periods=period).mean()


@_memoize
def rsi(series: pd.Series, period: int = 14) -> pd.Series:
    delta = series.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    # avg_loss == 0 with avg_gain > 0 is a pure advance: rs -> inf and RSI -> 100.
    # Masking that zero to NaN instead collapses it to the neutral 50 fill below,
    # which hides the most overbought reading the indicator can produce.
    with np.errstate(divide="ignore", invalid="ignore"):
        rs = avg_gain / avg_loss
    out = 100 - (100 / (1 + rs))
    # Remaining NaN is the warmup window, plus the flat 0/0 case where 50 is right.
    return out.fillna(50)


@_memoize
def macd(series: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9):
    fast_ema = ema(series, fast)
    slow_ema = ema(series, slow)
    macd_line = fast_ema - slow_ema
    signal_line = ema(macd_line, signal)
    hist = macd_line - signal_line
    return macd_line, signal_line, hist


@_memoize
def atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    high, low, close = df["high"], df["low"], df["close"]
    prev_close = close.shift(1)
    tr = pd.concat([
        (high - low),
        (high - prev_close).abs(),
        (low - prev_close).abs(),
    ], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()


@_memoize
def bollinger_bands(series: pd.Series, period: int = 20, std_mult: float = 2.0):
    mid = sma(series, period)
    std = series.rolling(period, min_periods=period).std()
    upper = mid + std_mult * std
    lower = mid - std_mult * std
    bandwidth = (upper - lower) / mid
    return upper, mid, lower, bandwidth


@_memoize
def adx(df: pd.DataFrame, period: int = 14) -> pd.Series:
    high, low, close = df["high"], df["low"], df["close"]
    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)
    tr = atr(df, period)  # reuse smoothed true range as denominator base
    plus_dm_s = pd.Series(plus_dm, index=df.index).ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    minus_dm_s = pd.Series(minus_dm, index=df.index).ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    plus_di = 100 * (plus_dm_s / tr.replace(0, np.nan))
    minus_di = 100 * (minus_dm_s / tr.replace(0, np.nan))
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    return dx.ewm(alpha=1 / period, min_periods=period, adjust=False).mean().fillna(0)


@_memoize
def stochastic(df: pd.DataFrame, k_period: int = 14, d_period: int = 3):
    low_min = df["low"].rolling(k_period, min_periods=k_period).min()
    high_max = df["high"].rolling(k_period, min_periods=k_period).max()
    k = 100 * (df["close"] - low_min) / (high_max - low_min).replace(0, np.nan)
    d = k.rolling(d_period, min_periods=d_period).mean()
    return k.fillna(50), d.fillna(50)


def swing_highs_lows(df: pd.DataFrame, window: int = 5):
    """Fractal-style swing points. A swing high/low is confirmed `window`
    bars later, so this is safe to use without lookahead if you only use
    it for bars older than `window`."""
    highs = df["high"]
    lows = df["low"]
    is_high = highs == highs.rolling(window * 2 + 1, center=True).max()
    is_low = lows == lows.rolling(window * 2 + 1, center=True).min()
    return is_high.fillna(False), is_low.fillna(False)


def support_resistance_levels(df: pd.DataFrame, window: int = 5, lookback: int = 200,
                               cluster_pct: float = 0.0015) -> dict:
    """Return clustered support/resistance price levels from recent swing points.

    Only uses data strictly in the past relative to the caller-supplied
    slice, so pass df.iloc[:-window] or similar when calling inside a
    walk-forward loop to avoid lookahead.
    """
    recent = df.tail(lookback)
    is_high, is_low = swing_highs_lows(recent, window=window)
    swing_prices = pd.concat([recent.loc[is_high, "high"], recent.loc[is_low, "low"]]).sort_values()

    levels = []
    for price in swing_prices:
        placed = False
        for lvl in levels:
            if abs(price - lvl["price"]) / lvl["price"] <= cluster_pct:
                lvl["price"] = (lvl["price"] * lvl["touches"] + price) / (lvl["touches"] + 1)
                lvl["touches"] += 1
                placed = True
                break
        if not placed:
            levels.append({"price": price, "touches": 1})

    levels.sort(key=lambda x: x["touches"], reverse=True)
    return {"levels": levels}


def session_of(timestamp: pd.Timestamp) -> str:
    """DST-aware Forex session classification using IANA time zones."""
    from zoneinfo import ZoneInfo
    ts = pd.Timestamp(timestamp)
    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    else:
        ts = ts.tz_convert("UTC")

    london = ts.tz_convert(ZoneInfo("Europe/London"))
    new_york = ts.tz_convert(ZoneInfo("America/New_York"))
    tokyo = ts.tz_convert(ZoneInfo("Asia/Tokyo"))
    sydney = ts.tz_convert(ZoneInfo("Australia/Sydney"))

    london_open = 8 <= london.hour < 17
    ny_open = 8 <= new_york.hour < 17
    tokyo_open = 9 <= tokyo.hour < 18
    sydney_open = 8 <= sydney.hour < 17

    if london_open and ny_open:
        return "london_ny_overlap"
    if london_open:
        return "london"
    if ny_open:
        return "new_york"
    if tokyo_open and sydney_open:
        return "sydney_tokyo"
    if tokyo_open:
        return "tokyo"
    if sydney_open:
        return "sydney"
    return "off_session"
