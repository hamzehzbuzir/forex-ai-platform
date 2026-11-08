"""Strategies with published, long-running evidence, pre-registered before
any run on our data (2026-11-07). Each class fixes its rules from the
original source; nothing here is tuned on the results.

Caveat, from the 2026-11-08 audit: R2 and R6 add a stop to a video strategy
(Rayner's RSI(10) pullback, both sides). That strategy had already been run
on both lab periods on 7 symbols, all main symbols except USDCAD, before R2
was written. For R2 and R6, 2016-2026 on those 7 symbols is therefore in
sample. Only USDCAD, the new pairs and 2010-2015 are unseen.

Research log (every variant ever run counts toward the multiple-testing
pool; do not delete entries that failed):
  R1 connors_rsi2            Connors & Alvarez, "Short Term Trading
                             Strategies That Work" (2008): RSI(2) pullback
                             in the direction of the 200-day trend.
  R2 rsi10_pullback_stop3    Rayner's RSI(10) pullback (both sides) with a
                             3 x ATR hard stop: the one change needed to make
                             the video's no-stop rule tradeable.
  R3 turtle_s1               Curtis Faith, "Way of the Turtle": System 1,
                             20-day breakout, 2N stop, 10-day exit.
  R4 london_breakout         The classic Asian-range breakout at the London
                             open (widely published; e.g. Kathy Lien, "Day
                             Trading and Swing Trading the Currency Market").
  R6 rsi10_pullback_stop3_h4  R2 unchanged on H4.
  R5 tsmom_monthly           Moskowitz, Ooi & Pedersen (2012) "Time series
                             momentum": hold the sign of the 12-month return,
                             re-decided monthly.
  R7 claude_chart_reader     Claude reads anonymised H4/H1/M15 gold charts
                             top-down and gives one plan per decision. Asked
                             for by the owner. Pre-registered 2026-11-08 in
                             scripts/chart_reader_test.py, which holds the
                             prompt, schedule, execution rules, controls and
                             pass rule. Test window: 2026-07-06..2026-11-05,
                             after the model's training cutoff.

Controls (not strategies; they test whether a result is more than chance):
  C1 r2_trend_random_control  Pre-registered 2026-11-08, before any run.
     Code: scripts/r2_random_control.py.
     Question: does R2's RSI(10) timing beat entering at random in the
     200-day trend direction?
     Kept identical to R2: symbols, periods, costs, the trend filter (close
     vs SMA(200) at the signal close), the intrabar stop of 3 x ATR(20)
     from the signal close, entry at the next open, and one position per
     symbol.
     Randomised:
       - Entries: for each symbol, period and direction, draw as many
         non-overlapping trades as R2 actually took, uniformly from the
         days that pass the trend filter.
       - Holding period: each trade's holding period comes from R2's own
         rule-exit holding periods (pooled over symbols, per direction).
         The trade exits at the open after that many bars unless stopped
         first.
     1000 draws, seed 20261108.
     Statistic: pooled PF per period. p = share of draws with
     PF >= R2's PF.
     Verdict, fixed now:
       - p < 0.05 in BOTH periods: the RSI timing adds value on the data
         R2 was found on. That is necessary but not sufficient; the
         holdouts (new pairs, 2010-2015) still decide.
       - Otherwise: no evidence that the timing beats chance. R2 can then
         only survive if it also beats this control on the holdouts.

Outcome. R2 was closed on 2026-11-08 under the C1 rule above, and must not
be traded.
  - C1 on the 8 main symbols gave p = 0.011 for 2016-21 and p = 0.156 for
    2021-26, so there is no evidence the timing beats chance.
  - R2 therefore had to beat C1 on the holdouts, and it did not. On EURJPY
    and NZDUSD it took 41 trades at PF 0.60 / 0.91, with C1 p = 0.73 / 0.52.
  - Audit wf_2bad2855-add: 3 lenses, each finding checked by a verifier told
    to refute it. It reproduced every number above and added:
      - On the three symbols R2's parent never saw (USDCAD, EURJPY, NZDUSD):
        62 trades, PF 0.72, -4.70 R.
      - Selection effect: among 22 no-edge tries with R2's trade shape, the
        best one reaches R2's 2016-21 PF 32% of the time. One that matches
        R2 in both periods turns up 3-8% of the time.
      - 2021-26: t = 0.89. Without 2025 the PF is 0.97. All the profit comes
        from 27 shorts. R2 sits at the 91st-95th percentile of its own
        parameter neighbourhood.
      - Rollover spread and swap modelled: PF falls from 1.90 / 1.28 to
        1.62 / 1.10. On New York close D1 bars, the 2016-21 PF falls to 1.66.
      - C1 draws each symbol independently, which narrows its null. A null
        that keeps R2's clustering gives p of about 0.02-0.035 for 2016-21
        instead of 0.011. The verdict does not change.

Outcome of R7, closed 2026-11-08: FAIL under its pre-registered rule, and
must not be traded. Files: data/validation/video/r7/.
  - 178 decisions (2026-07-06..2026-11-05): 160 plans, 18 no_trade, 84 filled,
    76 limits never reached.
  - PF 0.873, net -7.09 R, 33% winners. Exits: 55 stops, 23 targets, 6 timed.
  - PF 0.864 at doubled costs, and only 0.918 with no costs at all.
  - Random-side control: median PF 1.02, p = 0.80. Mirror PF 1.17, inside the
    random band, so it is not an edge the other way either.
  - Checks: trades passed (84 >= 60); PF failed; control failed; doubled costs
    failed; month share undefined because net R is negative.
  - Two independent reviews (wf_560b012d-a88): separate replay code matched
    all 178 decisions with 0 differences; all 534 charts rebuild from bars
    strictly before each decision; the tool-use audit is clean.
  - Deviations, each measured as not changing the verdict:
      - 8 decisions got two finished plans because the run was resumed; the
        last one was used (using the first instead: PF 0.855).
      - The prompt says the last candle is forming; at 12:00 all three are
        complete, and at 07:00 only H4 is forming.
      - The prompt does not say charts are bid prices.
      - Evaluator data-window commit b5137e1 landed 36 s after the main run
        started. No rule changed; the re-run output is byte-identical.
  - With 84 fills the 95% interval for PF is 0.51..1.38. R7 fails its rules;
    this does not prove that charts hold no edge.
  - Splits by slot or side (the 12:00 slot's PF 1.30) are post-hoc and are not
    evidence.

Signal-provider audit, 2026-11-08: the Telegram channel the owner used to
copy (JOKER FOREX, 2017-06..2026-11; the export stays outside the repo).
  - 2,113 signals extracted, 2,025 passed deterministic checks. In a manual
    sample of 50, side and instrument were all right and 14% had a field
    error. Quoted prices match the market at UTC+3 (median gap $0.52).
  - 79% of the channel's message ids are missing, which Telegram's docs tie
    to deletions. Any record built from it is survivorship-biased.
  - Gold, copying every instruction at 0.01 lot per unit: -$425 per unit, and
    a $500 account ends at $75 (low $42). Signals with added entries: -$3,329.
    The 99 signals with no stop: -$2,307. Dollar figures are approximate.
  - Direction skill, initial entries only: +$2,116, against +$4,051 for the
    same trades on the opposite side; random side p = 0.69.
  - Do not build on this method.

Data rule from 2026-11-08, set by the owner: only the last 6 years count.
- Build period: 2020-11..2024-11.
- Test period: 2024-11..2026-11, used once per strategy after its rules
  are frozen.
- Then a demo forward test.
- No older data is downloaded. The 2009-2015 holdout plan below is
  superseded.

Multiple-testing pool and data already used. From the audit's completeness
check, 2026-11-08:
  - Runs so far: R1-R6, the 13 video strategies and controls, and the
    app's 54 screen runs (subscription_entitlements.py). About 76 in all.
  - The audit itself added RSI-pullback grids:
      - 2625 variants on data that includes USDCAD, EURJPY and NZDUSD;
      - 270 variants on the main symbols;
      - 50 R2 variants on EURJPY and NZDUSD.
    For the RSI-pullback family those three pairs are no longer clean.
  - The new pairs are also correlated with the main set. EURJPY's July 2024
    stop-outs coincide with AUDJPY's and USDJPY's.
  - Clean data left:
      - 2009-2015, separated in time; downloading, with 2009 as the warm-up
        year;
      - pairs never loaded.
    Carry has seen AUDJPY 2016-2026 through the app's carry_trade run.
  - The app's real-money gate engine is optimistic. That is
    validate_on_dukascopy.py with ai_trading_engine/backtest/engine.py.
      - Its stops fill exactly at the stop level even through a gap, with
        no slippage.
      - Shorts trigger on the bid.
      - Today's AUDJPY swap is applied to every year.
    So carry_trade's PF of 1.11 is probably optimistic. Re-check it before
    it counts for anything.
  - Certification rule from now on: Gate A is only a screen. A strategy is
    certified by a pre-registered holdout used once. The holdout is judged
    against a control that keeps clustering, with a Holm correction for the
    number of tries. The verdict must also hold on New York close bars and
    on the broker's clock.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from video_strategy_lab import Order, Strategy
from video_strategies import Precomputed, Rayner_RSIPullback_8889, atr, rsi, sma


class ConnorsRSI2(Precomputed):
    """R1. Daily. Long: close > SMA200 and RSI(2) < 10 -> buy next open; exit
    at the next open after a close above SMA(5). Short mirror: close < SMA200
    and RSI(2) > 90, exit after a close below SMA(5). No stop in the
    original; results in ATR(20) units (nominal stop never executed)."""

    name = "r1_connors_rsi2"
    timeframe = "D1"
    source = "Connors & Alvarez 2008"
    warmup = 260

    def build(self, bars):
        c = bars["close"]
        r = rsi(c, 2).to_numpy()
        m200 = sma(c, 200).to_numpy()
        self._m5 = sma(c, 5).to_numpy()
        a = atr(bars, 20).to_numpy()
        self._c = cc = c.to_numpy()
        out = [None] * len(bars)
        for i in range(200, len(bars)):
            if cc[i] > m200[i] and r[i] < 10:
                out[i] = Order(1, cc[i] - a[i], None, intrabar_stop=False)
            elif cc[i] < m200[i] and r[i] > 90:
                out[i] = Order(-1, cc[i] + a[i], None, intrabar_stop=False)
        return out

    def manage(self, bars, j, trade, state):
        if trade.direction > 0 and self._c[j] > self._m5[j]:
            return "exit"
        if trade.direction < 0 and self._c[j] < self._m5[j]:
            return "exit"
        return None


class RSI10PullbackStop3(Rayner_RSIPullback_8889):
    """R2. Rayner's RSI(10)<30 / >70 pullback, both sides, exit RSI back
    past 40/60 or 10 days, plus a hard intrabar stop 3 x ATR(20) from the
    signal close. R = that 3 ATR risk."""

    name = "r2_rsi10_pullback_stop3"
    LONG_ONLY = False

    def build(self, bars):
        out = super().build(bars)
        a = atr(bars, 20).to_numpy()
        c = bars["close"].to_numpy()
        for i, o in enumerate(out):
            if o is not None:
                out[i] = Order(o.direction, c[i] - o.direction * 3 * a[i], None, intrabar_stop=True)
        return out


class TurtleS1(Precomputed):
    """R3. Daily. Long when the close breaks above the highest high of the
    previous 20 days (enter next open); short on a close below the lowest
    low of 20 days. Stop 2N (N = ATR(20)) from the signal close. Exit at the
    next open after a close below the 10-day low (long) / above the 10-day
    high (short). The original enters intraday on a stop order and skips a
    breakout after a winning one; both simplifications are noted, neither
    tuned."""

    name = "r3_turtle_s1"
    timeframe = "D1"
    source = "Faith, Way of the Turtle (2007)"
    warmup = 60

    def build(self, bars):
        h, l, c = bars["high"], bars["low"], bars["close"]
        hh20 = h.shift(1).rolling(20).max().to_numpy()
        ll20 = l.shift(1).rolling(20).min().to_numpy()
        self._hh10 = h.shift(1).rolling(10).max().to_numpy()
        self._ll10 = l.shift(1).rolling(10).min().to_numpy()
        n = atr(bars, 20).to_numpy()
        self._c = cc = c.to_numpy()
        out = [None] * len(bars)
        for i in range(25, len(bars)):
            if cc[i] > hh20[i]:
                out[i] = Order(1, cc[i] - 2 * n[i], None)
            elif cc[i] < ll20[i]:
                out[i] = Order(-1, cc[i] + 2 * n[i], None)
        return out

    def manage(self, bars, j, trade, state):
        if trade.direction > 0 and self._c[j] < self._ll10[j]:
            return "exit"
        if trade.direction < 0 and self._c[j] > self._hh10[j]:
            return "exit"
        return None


class LondonBreakout(Precomputed):
    """R4. M15. Asian range = high/low of the bars from 02:00 to 08:45
    server time (EET = London + 2h all year, so 00:00-07:00 London). From
    09:00 to 12:45 server, the first M15 close beyond the range enters at the
    next open. Stop = the opposite side of the range; target = 1R; any open
    trade is closed at 22:45 server. One trade per day. Ranges wider than
    1.5 x the previous day's ATR(14) are skipped (a range that wide is
    already the day's move)."""

    name = "r4_london_breakout"
    timeframe = "M15"
    source = "Asian-range breakout at the London open (Lien 2008)"

    def build(self, bars):
        idx = bars.index
        hr = idx.hour.to_numpy()
        mn = idx.minute.to_numpy()
        h, l, c = (bars[k].to_numpy() for k in ("high", "low", "close"))
        self._exit_bar = (hr == 22) & (mn == 45)
        day = idx.normalize()
        d1 = bars.resample("1D").agg({"high": "max", "low": "min", "close": "last"}).dropna()
        prev = d1["close"].shift(1)
        tr = pd.concat([d1["high"] - d1["low"], (d1["high"] - prev).abs(), (d1["low"] - prev).abs()], axis=1).max(axis=1)
        datr = tr.ewm(alpha=1 / 14, adjust=False).mean().shift(1)  # previous day's ATR
        datr_map = datr.reindex(day).to_numpy()
        out = [None] * len(bars)
        cur_day = None
        rh = rl = None
        traded = False
        for i in range(len(bars)):
            if day[i] != cur_day:
                cur_day, rh, rl, traded = day[i], -np.inf, np.inf, False
            if 2 <= hr[i] < 9:
                rh, rl = max(rh, h[i]), min(rl, l[i])
                continue
            if traded or not (9 <= hr[i] < 13) or not np.isfinite(rh):
                continue
            width = rh - rl
            if not (width > 0) or np.isnan(datr_map[i]) or width > 1.5 * datr_map[i]:
                continue
            if c[i] > rh:
                out[i] = Order(1, rl, c[i] + (c[i] - rl))
                traded = True
            elif c[i] < rl:
                out[i] = Order(-1, rh, c[i] - (rh - c[i]))
                traded = True
        return out

    def manage(self, bars, j, trade, state):
        return "exit" if self._exit_bar[j] else None


class TSMOMMonthly(Precomputed):
    """R5. Daily data, decided at the last daily bar of each month: hold
    long if the close is above the close 252 trading days earlier, short if
    below; re-decided every month end (exit at the next open, then the new
    position). Stop: a 3 x ATR(20) catastrophe stop. R = that 3 ATR."""

    name = "r5_tsmom_monthly"
    timeframe = "D1"
    source = "Moskowitz, Ooi & Pedersen 2012"
    warmup = 300

    def build(self, bars):
        c = bars["close"]
        ret = (c / c.shift(252) - 1).to_numpy()
        a = atr(bars, 20).to_numpy()
        cc = c.to_numpy()
        month = bars.index.to_period("M")
        self._month_end = np.r_[month[1:] != month[:-1], False]
        out = [None] * len(bars)
        for i in range(253, len(bars)):
            if self._month_end[i] and not np.isnan(ret[i]) and ret[i] != 0:
                d = 1 if ret[i] > 0 else -1
                out[i] = Order(d, cc[i] - d * 3 * a[i], None)
        return out

    def manage(self, bars, j, trade, state):
        return "exit" if self._month_end[j] else None


class RSI10PullbackStop3_H4(RSI10PullbackStop3):
    """R6. R2's rules unchanged, on H4 bars instead of D1 (SMA200, RSI(10),
    ATR(20), 10-bar time exit all counted in H4 bars). Pre-registered as one
    try to see whether the effect holds at a faster pace with more trades."""

    name = "r6_rsi10_pullback_stop3_h4"
    timeframe = "H4"


RESEARCH = {
    "r6_rsi10_pullback_stop3_h4": RSI10PullbackStop3_H4,
    "r1_connors_rsi2": ConnorsRSI2,
    "r2_rsi10_pullback_stop3": RSI10PullbackStop3,
    "r3_turtle_s1": TurtleS1,
    "r4_london_breakout": LondonBreakout,
    "r5_tsmom_monthly": TSMOMMonthly,
}
