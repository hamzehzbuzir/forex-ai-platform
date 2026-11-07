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


class Precomputed(Strategy):
    """Signals computed once over the whole history by a sequential state
    machine in build(); entry() just reads them. Setups that fire while a
    position is still open are skipped by the lab, as a trader holding one
    position would skip them."""

    def build(self, bars: pd.DataFrame) -> list:
        raise NotImplementedError

    def prepare(self, bars):
        self._orders = self.build(bars)
        return bars

    def entry(self, bars, i):
        return self._orders[i]


def _hammer(o, h, l, c) -> bool:
    body = abs(c - o)
    rng = h - l
    lower = min(o, c) - l
    return rng > 0 and lower >= 2 * body and c >= l + rng / 2


def _shooting_star(o, h, l, c) -> bool:
    body = abs(c - o)
    rng = h - l
    upper = h - max(o, c)
    return rng > 0 and upper >= 2 * body and c <= l + rng / 2


def _bull_engulf(po, pc, o, c) -> bool:
    return c > o and o <= min(po, pc) and c >= max(po, pc)


def _bear_engulf(po, pc, o, c) -> bool:
    return c < o and o >= max(po, pc) and c <= min(po, pc)


class TTC_RSIMomentum(Precomputed):
    """The Trading Channel, "Super Easy RSI Indicator Strategy For Beginners"
    (ZTIj7YDrQPo). RSI used as MOMENTUM, not reversal: buy when RSI(10)
    crosses above 70, sell when it crosses below 30, on H1. Stop 5 pips
    beyond the signal candle; target 1.3R. After any signal, no new one until
    a later bar touches the 20 EMA. Presenter's claim: 32 wins / 17 losses
    over 3 months of GBPUSD H1."""

    name = "ttc_rsi_momentum"
    timeframe = "H1"
    source = "youtube.com/watch?v=ZTIj7YDrQPo"

    def build(self, bars):
        pip = self.pip
        r = rsi(bars["close"], 10).to_numpy()
        e20 = ema(bars["close"], 20).to_numpy()
        h, l, c = (bars[k].to_numpy() for k in ("high", "low", "close"))
        out = [None] * len(bars)
        armed = True
        for i in range(1, len(bars)):
            if not armed and l[i] <= e20[i] <= h[i]:
                armed = True
                continue  # the touch bar re-arms; the next cross is tradable
            if not armed or np.isnan(r[i - 1]):
                continue
            if r[i - 1] <= 70 < r[i]:
                stop = l[i] - 5 * pip
                out[i] = Order(1, stop, c[i] + 1.3 * (c[i] - stop))
                armed = False
            elif r[i - 1] >= 30 > r[i]:
                stop = h[i] + 5 * pip
                out[i] = Order(-1, stop, c[i] - 1.3 * (stop - c[i]))
                armed = False
        return out


class TTC_200EMA_PullbackTo50(Precomputed):
    """The Trading Channel, "3 Profitable 200 Moving Average Strategies",
    strategy 1 (Zn6z7tOGlrE). Trend = close beyond EMA200; after a new swing
    extreme (beyond the last 2/2 fractal pivot) wait for a wick touch of the
    EMA50, then enter on the first hammer/shooting star or engulfing candle.
    Stop at the trigger candle's extreme, target 2R. One shot per pullback:
    locked until a new extreme and a fresh EMA50 touch, or a flip of side.
    Timeframe: 'every time frame'; examples were 4H, so H4."""

    name = "ttc_200ema_pullback_50"
    timeframe = "H4"
    source = "youtube.com/watch?v=Zn6z7tOGlrE (strategy 1)"

    def build(self, bars):
        o, h, l, c = (bars[k].to_numpy() for k in ("open", "high", "low", "close"))
        e50 = ema(bars["close"], 50).to_numpy()
        e200 = ema(bars["close"], 200).to_numpy()
        n = len(bars)
        out = [None] * n
        piv_hi = piv_lo = None
        # per side: state in {"new", "touch", "trigger", "locked"}, ext = leg extreme
        L = {"st": "new", "ext": None}
        S = {"st": "new", "ext": None}
        for i in range(4, n):
            p = i - 2  # fractal confirmed two bars later
            if h[p] == h[p - 2:p + 3].max():
                piv_hi = h[p]
            if l[p] == l[p - 2:p + 3].min():
                piv_lo = l[p]
            # ---- long side
            if c[i] <= e200[i]:
                L = {"st": "new", "ext": None}
            else:
                st = L["st"]
                if st == "new":
                    if piv_hi is not None and h[i] > piv_hi:
                        L = {"st": "touch", "ext": h[i]}
                elif st == "locked":
                    if h[i] > L["ext"]:
                        L = {"st": "touch", "ext": h[i]}
                else:
                    L["ext"] = max(L["ext"], h[i])
                    if st == "touch" and l[i] <= e50[i]:
                        L["st"] = st = "trigger"
                    if st == "trigger" and (_hammer(o[i], h[i], l[i], c[i]) or _bull_engulf(o[i - 1], c[i - 1], o[i], c[i])):
                        stop = l[i]
                        out[i] = Order(1, stop, c[i] + 2 * (c[i] - stop), "long")
                        L["st"] = "locked"
            # ---- short side
            if c[i] >= e200[i]:
                S = {"st": "new", "ext": None}
            else:
                st = S["st"]
                if st == "new":
                    if piv_lo is not None and l[i] < piv_lo:
                        S = {"st": "touch", "ext": l[i]}
                elif st == "locked":
                    if l[i] < S["ext"]:
                        S = {"st": "touch", "ext": l[i]}
                else:
                    S["ext"] = min(S["ext"], l[i])
                    if st == "touch" and h[i] >= e50[i]:
                        S["st"] = st = "trigger"
                    if st == "trigger" and out[i] is None and (_shooting_star(o[i], h[i], l[i], c[i]) or _bear_engulf(o[i - 1], c[i - 1], o[i], c[i])):
                        stop = h[i]
                        out[i] = Order(-1, stop, c[i] - 2 * (stop - c[i]), "short")
                        S["st"] = "locked"
        return out


class TTC_200EMA_CrossRetest(Precomputed):
    """The Trading Channel, "3 Profitable 200 Moving Average Strategies",
    strategy 3 (Zn6z7tOGlrE). After a long stretch on one side of EMA200,
    price closes across it; then 5 consecutive bars must not touch the EMA (a
    touch resets the count); then wait for a pullback touch and enter on the
    first candle in the new direction closing back beyond the EMA. Stop at
    the pullback extreme (touch bar through trigger bar), target 1.4R (his
    own fixed rule).

    Interpretations, fixed before any run:
    - "long period with space from the 200" is not quantified in the video.
      PRIOR_BARS = 50 (about 8 trading days on H4): the 50 bars before the
      cross all lie fully on the other side of the EMA200. Chosen once, not
      tuned.
    - While armed and before the touch, a close back on the original side
      cancels the setup. After the touch bar, a close back on the original
      side also cancels it (the touch bar itself may close anywhere)."""

    name = "ttc_200ema_cross_retest"
    timeframe = "H4"
    source = "youtube.com/watch?v=Zn6z7tOGlrE (strategy 3)"
    PRIOR_BARS = 50

    def build(self, bars):
        o, h, l, c = (bars[k].to_numpy() for k in ("open", "high", "low", "close"))
        e = ema(bars["close"], 200).to_numpy()
        n = len(bars)
        out = [None] * n
        N = self.PRIOR_BARS
        above = l > e  # bar fully above
        below = h < e  # bar fully below
        st = None  # dict(dir, phase, count, ext)
        for i in range(max(N + 1, 201), n):
            if st is None:
                if c[i - 1] <= e[i - 1] and c[i] > e[i] and below[i - N:i].all():
                    st = {"d": 1, "ph": "count", "k": 0}
                elif c[i - 1] >= e[i - 1] and c[i] < e[i] and above[i - N:i].all():
                    st = {"d": -1, "ph": "count", "k": 0}
                continue
            d = st["d"]
            on_side = above[i] if d > 0 else below[i]
            wrong_close = (c[i] < e[i]) if d > 0 else (c[i] > e[i])
            touch = (l[i] <= e[i]) if d > 0 else (h[i] >= e[i])
            if st["ph"] == "count":
                if wrong_close:
                    st = None
                elif on_side:
                    st["k"] += 1
                    if st["k"] >= 5:
                        st["ph"] = "armed"
                else:
                    st["k"] = 0
            elif st["ph"] == "armed":
                if wrong_close and not touch:
                    st = None
                elif touch:
                    st["ph"] = "pull"
                    st["ext"] = l[i] if d > 0 else h[i]
                    st["touch_i"] = i
                    st = self._maybe_trigger(st, i, o, h, l, c, e, out)
            elif st["ph"] == "pull":
                st["ext"] = min(st["ext"], l[i]) if d > 0 else max(st["ext"], h[i])
                st = self._maybe_trigger(st, i, o, h, l, c, e, out)
                if st is not None and wrong_close:
                    st = None
        return out

    @staticmethod
    def _maybe_trigger(st, i, o, h, l, c, e, out):
        d = st["d"]
        if d > 0 and c[i] > o[i] and c[i] > e[i]:
            stop = st["ext"]
            out[i] = Order(1, stop, c[i] + 1.4 * (c[i] - stop))
            return None
        if d < 0 and c[i] < o[i] and c[i] < e[i]:
            stop = st["ext"]
            out[i] = Order(-1, stop, c[i] - 1.4 * (stop - c[i]))
            return None
        return st


class Rayner_TrendFollowing(Precomputed):
    """Rayner Teo, "A Simple Trend Following Strategy (Backed By Data)"
    (ggnIGZiDoFY). Daily. Long when today's close is the highest close of the
    last 200 days, short when it is the lowest. Exit with a Chandelier Exit
    (length 20, 6 x ATR) acting on the close: exit at the next open after a
    daily close beyond the line; the line only moves in the trade's favour.
    No target. His claim: +2864% since 2000 on a 20-market futures
    portfolio that included 5 currency pairs.

    Interpretation: standard Chandelier (Wilder ATR(20), extreme = highest /
    lowest close of 20 days). Swap is not modelled - for trades held for
    weeks it can matter in either direction."""

    name = "rayner_trend_following"
    timeframe = "D1"
    source = "youtube.com/watch?v=ggnIGZiDoFY"
    warmup = 260

    def build(self, bars):
        c = bars["close"]
        a = atr(bars, 20)
        self._long_line = (c.rolling(20).max() - 6 * a).to_numpy()
        self._short_line = (c.rolling(20).min() + 6 * a).to_numpy()
        hi200 = c.rolling(200).max().to_numpy()
        lo200 = c.rolling(200).min().to_numpy()
        cc = c.to_numpy()
        self._c = cc
        out = [None] * len(bars)
        for i in range(200, len(bars)):
            if cc[i] >= hi200[i] and cc[i] > self._long_line[i]:
                out[i] = Order(1, self._long_line[i], None, intrabar_stop=False)
            elif cc[i] <= lo200[i] and cc[i] < self._short_line[i]:
                out[i] = Order(-1, self._short_line[i], None, intrabar_stop=False)
        return out

    def manage(self, bars, j, trade, state):
        line = state.get("line", trade.stop)
        if trade.direction > 0:
            if self._c[j] < line:
                return "exit"
            state["line"] = max(line, self._long_line[j])
        else:
            if self._c[j] > line:
                return "exit"
            state["line"] = min(line, self._short_line[j])
        return None


class TTC_FourToOne_EMA50(Precomputed):
    """The Trading Channel, "Simple 4/1 Reward To Risk Ratio Strategy"
    (w5-r5B7AVVQ), strategy A, 15m. A close crosses above EMA50; at least one
    later candle does not touch the EMA ("space"); then a candle touches the
    EMA and a bullish engulfing forms at that touch. Enter at the engulfing
    close. Stop = low of the two-candle pattern - 1 x ATR(14); target 4R
    (he also tested 2R). Only the first such setup after each cross. Shorts
    mirror. His claim: 42 trades in ~2 months of NZDUSD, +28R at 4R."""

    name = "ttc_4to1_ema50_m15"
    timeframe = "M15"
    source = "youtube.com/watch?v=w5-r5B7AVVQ (strategy A)"
    RR = 4.0

    def build(self, bars):
        o, h, l, c = (bars[k].to_numpy() for k in ("open", "high", "low", "close"))
        e = ema(bars["close"], 50).to_numpy()
        a = atr(bars, 14).to_numpy()
        n = len(bars)
        out = [None] * n
        st = None  # {"d", "space"}
        for i in range(60, n):
            if c[i - 1] <= e[i - 1] and c[i] > e[i]:
                st = {"d": 1, "space": False}
                continue
            if c[i - 1] >= e[i - 1] and c[i] < e[i]:
                st = {"d": -1, "space": False}
                continue
            if st is None:
                continue
            d = st["d"]
            touch_now = l[i] <= e[i] <= h[i]
            touch_prev = l[i - 1] <= e[i - 1] <= h[i - 1]
            if not st["space"]:
                if (l[i] > e[i]) if d > 0 else (h[i] < e[i]):
                    st["space"] = True
                continue
            if not (touch_now or touch_prev):
                continue
            if d > 0 and _bull_engulf(o[i - 1], c[i - 1], o[i], c[i]):
                stop = min(l[i], l[i - 1]) - a[i]
                out[i] = Order(1, stop, c[i] + self.RR * (c[i] - stop))
                st = None
            elif d < 0 and _bear_engulf(o[i - 1], c[i - 1], o[i], c[i]):
                stop = max(h[i], h[i - 1]) + a[i]
                out[i] = Order(-1, stop, c[i] - self.RR * (stop - c[i]))
                st = None
        return out


class TTC_FourToOne_EMA50_2R(TTC_FourToOne_EMA50):
    """Same video, the 2R variant he also reported (+24R over 42 trades)."""

    name = "ttc_4to1_ema50_m15_2r"
    RR = 2.0


class TTC_FourToOne_Random1800(Precomputed):
    """The Trading Channel, "Simple 4/1 Reward To Risk Ratio Strategy"
    (w5-r5B7AVVQ), strategy B - presented as deliberately random to show
    that a 4R target alone makes money: every day take the 15m candle at
    18:00 New York time; long if it closed green, short if red. Stop 3 x
    ATR(14), target 4R. His claim on USDJPY: 106 trades, 28 wins, +34R.

    Clock: bars are on EET server time, which is New York + 7 hours, so
    18:00 New York = the bar opening 01:00 server time. That is one hour
    after the daily rollover, when real spreads are often wider than the
    fixed spread modelled here, so this run is if anything optimistic."""

    name = "ttc_4to1_random_1800ny"
    timeframe = "M15"
    source = "youtube.com/watch?v=w5-r5B7AVVQ (strategy B)"

    def build(self, bars):
        o, c = bars["open"].to_numpy(), bars["close"].to_numpy()
        a = atr(bars, 14).to_numpy()
        idx = bars.index
        hit = (idx.hour == 1) & (idx.minute == 0)
        out = [None] * len(bars)
        for i in np.flatnonzero(hit):
            if i < 20 or c[i] == o[i]:
                continue
            d = 1 if c[i] > o[i] else -1
            stop = c[i] - d * 3 * a[i]
            out[i] = Order(d, stop, c[i] + d * 4 * 3 * a[i])
        return out


def _fractal_points(h, l, i_conf):
    """Swing high/low confirmed at bar i_conf (2-bar fractal centred at
    i_conf - 2). Returns (hi or None, lo or None)."""
    p = i_conf - 2
    hi = h[p] if h[p] == h[p - 2:p + 3].max() else None
    lo = l[p] if l[p] == l[p - 2:p + 3].min() else None
    return hi, lo


def _long_only_ema_structure(o, h, l, c, e, a, rr=2.0):
    """Long side of TTC 4n04lsrFPLc in one price orientation (shorts are run
    through this with negated prices). Returns {i: (stop, target)}."""
    n = len(c)
    sig = {}
    swings = []  # (bar index, price) of every confirmed swing high and low
    piv_hi = None
    ph = "new"
    for i in range(4, n):
        shi, slo = _fractal_points(h, l, i)
        if shi is not None:
            swings.append((i - 2, shi))
            piv_hi = shi
        if slo is not None:
            swings.append((i - 2, slo))
        if ph == "new":
            if piv_hi is not None and h[i] > piv_hi and c[i] > e[i]:
                ph, nh_i, nh_hi = "pull", i, h[i]
            continue
        if h[i] > nh_hi and c[i] > e[i] and ph == "pull":
            nh_i, nh_hi = i, h[i]  # trend leg still extending: re-anchor
            continue
        if ph == "pull":
            if l[i] <= e[i]:
                low = l[nh_i:i + 1].min()
                lo_z, hi_z = low - 0.5 * a[i], low + 0.5 * a[i]
                tests = sum(1 for (k, px) in swings if nh_i - 200 <= k < nh_i and lo_z <= px <= hi_z)
                if tests >= 2:
                    ph, zone = "trig", (lo_z, hi_z)
            continue
        # ph == "trig"
        if c[i] < zone[0] or h[i] > nh_hi:
            ph = "new"
            continue
        if c[i] > h[i - 1] and l[i] <= zone[1] and h[i] >= zone[0]:
            stop = l[nh_i:i].min()
            if c[i] > stop:
                sig[i] = (stop, c[i] + rr * (c[i] - stop))
            ph = "new"
    return sig


class TTC_50EMA_Structure(Precomputed):
    """The Trading Channel, "The Only Trading Strategy I Would Use If I
    Started Over" (4n04lsrFPLc) - the 6-rule checklist shown at 11:14, 4H:
    (1) a new high above the last swing high, closing above the 50 EMA;
    (2) a pullback touching the 50 EMA; (3) at a structure level tested at
    least twice; (4) a "close above" candle (close > previous high) - enter
    at its close; (5) stop below the pullback's swing low; (6) target 2R.
    Shorts mirror.

    Interpretations (the video draws structure by eye; fixed before running,
    not tuned): swings are 2-bar fractals; the structure zone is the
    pullback low +/- 0.5 x ATR(14); "tested twice" = at least 2 swing
    points inside that zone in the 200 bars before the new high; touch only
    ("close to" is not quantified); the setup is cancelled by a close below
    the zone or a new high before a trigger."""

    name = "ttc_50ema_structure"
    timeframe = "H4"
    source = "youtube.com/watch?v=4n04lsrFPLc"

    def build(self, bars):
        o, h, l, c = (bars[k].to_numpy() for k in ("open", "high", "low", "close"))
        e = ema(bars["close"], 50).to_numpy()
        a = atr(bars, 14).to_numpy()
        out = [None] * len(bars)
        for i, (stop, tgt) in _long_only_ema_structure(o, h, l, c, e, a).items():
            out[i] = Order(1, stop, tgt)
        for i, (stop, tgt) in _long_only_ema_structure(-o, -l, -h, -c, -e, a).items():
            if out[i] is None:
                out[i] = Order(-1, -stop, -tgt)
        return out


class Rayner_RSIPullback_8889(Precomputed):
    """Rayner Teo, "This SIMPLE Trading Strategy Has A 88.89% Winning Rate"
    (W8ENIXvcGlQ), credited to Larry Connors. Daily, long only: close above
    the 200-day SMA and RSI(10) below 30 -> buy next open. Exit at the next
    open after RSI(10) closes above 40, or after 10 trading days. No stop.
    His claim (SPY 1996-2019, zero costs): 36 trades, 88.89% winners.

    There is no stop, so R is not defined by the video. Results are
    expressed in units of ATR(20) at entry (the nominal stop below is never
    executed - intrabar_stop=False)."""

    name = "rayner_rsi_pullback_8889"
    timeframe = "D1"
    source = "youtube.com/watch?v=W8ENIXvcGlQ"
    warmup = 260
    LONG_ONLY = True

    def build(self, bars):
        c = bars["close"]
        r = rsi(c, 10).to_numpy()
        self._r = r
        m = sma(c, 200).to_numpy()
        a = atr(bars, 20).to_numpy()
        cc = c.to_numpy()
        out = [None] * len(bars)
        for i in range(200, len(bars)):
            if cc[i] > m[i] and r[i] < 30:
                out[i] = Order(1, cc[i] - a[i], None, intrabar_stop=False)
            elif not self.LONG_ONLY and cc[i] < m[i] and r[i] > 70:
                out[i] = Order(-1, cc[i] + a[i], None, intrabar_stop=False)
        return out

    def manage(self, bars, j, trade, state):
        state["days"] = state.get("days", 0) + 1
        r = self._r[j]
        if state["days"] >= 10:
            return "exit"
        if trade.direction > 0 and r > 40:
            return "exit"
        if trade.direction < 0 and r < 60:
            return "exit"
        return None


class Rayner_RSIPullback_8889_Both(Rayner_RSIPullback_8889):
    """Mirror added for FX (no long-term upward drift like stocks): short
    below the 200 SMA when RSI(10) > 70, exit when RSI < 60 or 10 days. The
    mirror is OUR addition, reported separately from the literal rule."""

    name = "rayner_rsi_pullback_8889_both"
    LONG_ONLY = False


class Rayner_50MA_ThirdTest(Precomputed):
    """Rayner Teo, "The Only Moving Average Strategy You'll Ever Need"
    (CkEaXz9FHF4). In an uptrend (higher highs and higher lows), trade only
    the 3rd or later pullback to the 50 SMA; a pullback counts as a new test
    only if price broke the previous swing high since the last test.
    Trigger: hammer or bullish engulfing at the touch; enter next open.
    Stop = pullback swing low - 1 x ATR(20, SMA). Target = the prior swing
    high. 4H (he also uses 8H/D1). Shorts mirror.

    Interpretations (judged by eye in the video): 2-bar fractal swings;
    trend = last two swing highs rising and last two swing lows rising;
    touch = low <= SMA50 (strict); trigger on the touch bar or the next
    bar."""

    name = "rayner_50ma_third_test"
    timeframe = "H4"
    source = "youtube.com/watch?v=CkEaXz9FHF4"

    def build(self, bars):
        o, h, l, c = (bars[k].to_numpy() for k in ("open", "high", "low", "close"))
        m = sma(bars["close"], 50).to_numpy()
        tr = pd.concat([bars["high"] - bars["low"], (bars["high"] - bars["close"].shift()).abs(),
                        (bars["low"] - bars["close"].shift()).abs()], axis=1).max(axis=1)
        a = tr.rolling(20).mean().to_numpy()
        out = [None] * len(bars)
        for i, (stop, tgt) in self._long(o, h, l, c, m, a).items():
            out[i] = Order(1, stop, tgt)
        for i, (stop, tgt) in self._long(-o, -l, -h, -c, -m, a).items():
            if out[i] is None:
                out[i] = Order(-1, -stop, -tgt)
        return out

    @staticmethod
    def _long(o, h, l, c, m, a):
        sig = {}
        his, los = [], []
        tests = 0
        armed = True  # a fresh test may be counted
        touch_i = None
        for i in range(60, len(c)):
            shi, slo = _fractal_points(h, l, i)
            if shi is not None:
                his.append(shi)
            if slo is not None:
                los.append(slo)
                if len(los) >= 2 and los[-1] <= los[-2]:
                    tests, armed = 0, True  # higher-low structure broken
            uptrend = len(his) >= 2 and len(los) >= 2 and his[-1] > his[-2] and los[-1] > los[-2]
            if his and h[i] > his[-1]:
                armed = True
            if not uptrend or np.isnan(m[i]) or np.isnan(a[i]):
                continue
            if l[i] <= m[i] and armed:
                tests += 1
                armed = False
                touch_i = i
            if touch_i is not None and i - touch_i <= 1 and tests >= 3:
                trig = _hammer(o[i], h[i], l[i], c[i]) or _bull_engulf(o[i - 1], c[i - 1], o[i], c[i])
                if trig:
                    stop = l[touch_i - 5:i + 1].min() - a[i]
                    tgt = his[-1]
                    if tgt > c[i] > stop:
                        sig[i] = (stop, tgt)
                    touch_i = None
        return sig


class TTC_20EMA_After123(Precomputed):
    """The Trading Channel, "The Moving Average Trading Strategy I Was Never
    Going To Share" (PLfJkb5Ydbw), 4H. After a reversal (1-2-3 move, or one
    impulsive break of the last swing high), wait for the first pullback to
    the 20 EMA at a structure level tested several times; a hammer in that
    zone followed by a green candle -> enter at the green close. Stop =
    hammer low - 1 x ATR(14); target 1.4R. Shorts mirror (shooting star,
    then a red candle with a bigger body than the one before).

    Interpretations: 2-bar fractal swings; "reversal" = a bar breaking the
    last swing high after the previous swing high was LOWER than the one
    before it (a downtrend existed); structure zone = EMA20 +/- 0.5 ATR(14)
    holding >= 2 swing points in the prior 200 bars; setup cancelled by a
    close below the zone; for longs any green confirmation candle counts
    (as stated)."""

    name = "ttc_20ema_after_123"
    timeframe = "H4"
    source = "youtube.com/watch?v=PLfJkb5Ydbw"

    def build(self, bars):
        o, h, l, c = (bars[k].to_numpy() for k in ("open", "high", "low", "close"))
        e = ema(bars["close"], 20).to_numpy()
        a = atr(bars, 14).to_numpy()
        out = [None] * len(bars)
        for i, (stop, tgt) in self._long(o, h, l, c, e, a, strict_body=False).items():
            out[i] = Order(1, stop, tgt)
        for i, (stop, tgt) in self._long(-o, -l, -h, -c, -e, a, strict_body=True).items():
            if out[i] is None:
                out[i] = Order(-1, -stop, -tgt)
        return out

    @staticmethod
    def _long(o, h, l, c, e, a, strict_body):
        sig = {}
        his, swings = [], []
        ph, zone, hammer_i = "wait", None, None
        for i in range(30, len(c)):
            shi, slo = _fractal_points(h, l, i)
            if shi is not None:
                his.append(shi)
                swings.append((i - 2, shi))
            if slo is not None:
                swings.append((i - 2, slo))
            if ph == "wait":
                if len(his) >= 2 and his[-1] < his[-2] and h[i] > his[-1]:
                    ph = "pull"
                continue
            if ph == "pull":
                if l[i] <= e[i]:
                    lo_z, hi_z = e[i] - 0.5 * a[i], e[i] + 0.5 * a[i]
                    tests = sum(1 for (k, px) in swings if i - 200 <= k < i - 2 and lo_z <= px <= hi_z)
                    if tests >= 2:
                        ph, zone = "zone", (lo_z, hi_z)
                    else:
                        ph = "wait"  # first pullback had no structure: skip this trend
                        continue
                else:
                    continue
            # ph == "zone": look for hammer then green confirmation
            if c[i] < zone[0]:
                ph, hammer_i = "wait", None
                continue
            if hammer_i is not None and i == hammer_i + 1:
                body_ok = (abs(c[i] - o[i]) > abs(c[i - 1] - o[i - 1])) if strict_body else True
                if c[i] > o[i] and body_ok:
                    stop = l[hammer_i] - a[i]
                    sig[i] = (stop, c[i] + 1.4 * (c[i] - stop))
                    ph, hammer_i = "wait", None
                    continue
            body = abs(c[i] - o[i])
            lower = min(o[i], c[i]) - l[i]
            upper = h[i] - max(o[i], c[i])
            if lower >= 2 * body and lower > upper and l[i] <= zone[1] and h[i] >= zone[0]:
                hammer_i = i
            elif hammer_i is not None and i > hammer_i:
                hammer_i = None
        return sig


REGISTRY: dict[str, type[Strategy]] = {
    "rayner_rsi_pullback_8889": Rayner_RSIPullback_8889,
    "rayner_rsi_pullback_8889_both": Rayner_RSIPullback_8889_Both,
    "rayner_50ma_third_test": Rayner_50MA_ThirdTest,
    "ttc_20ema_after_123": TTC_20EMA_After123,
    "ttc_50ema_structure": TTC_50EMA_Structure,
    "rayner_trend_following": Rayner_TrendFollowing,
    "ttc_4to1_ema50_m15": TTC_FourToOne_EMA50,
    "ttc_4to1_ema50_m15_2r": TTC_FourToOne_EMA50_2R,
    "ttc_4to1_random_1800ny": TTC_FourToOne_Random1800,
    "sanity_random": SanityRandom,
    "ttc_rsi_momentum": TTC_RSIMomentum,
    "ttc_200ema_pullback_50": TTC_200EMA_PullbackTo50,
    "ttc_200ema_cross_retest": TTC_200EMA_CrossRetest,
}
