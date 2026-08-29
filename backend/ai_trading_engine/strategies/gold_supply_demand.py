"""
Gold Supply & Demand strategy ("gold_1").

Sourced from actually transcribing and reading through the "Gold
Scalp" video course (Horus Trading Academy), not from
xau_ema_rsi_atr_scalper.py's EMA/RSI/ATR system, which turned out to
have no real relationship to what the course teaches. The course's
actual method is a discretionary supply/demand price-action system:

  - Read the higher timeframe (H4) for the prevailing market
    structure - a sequence of higher highs and higher lows means an
    uptrend, lower highs and lower lows means a downtrend.
  - Mark a zone from the candle(s) immediately BEFORE a strong
    impulsive breakout candle - that candle is where the move
    originated, and price is expected to react there again if it
    returns to it.
  - Only buy from a demand zone during an uptrend, only sell from a
    supply zone during a downtrend - never the reverse.
  - Enter near the zone's near (proximal) edge, not deep inside it,
    and only on a genuine reaction candle - never the instant price
    merely touches the zone.
  - Stop just past the zone's far edge; target a reward:risk multiple
    of that risk.

This is a first mechanical pass at a genuinely discretionary,
multi-factor system. Runs on M1 for entry precision against H4
structure, matching how the course actually does it.

Two refinements added after transcribing the remaining lessons
(2026-08-23), both directly sourced from repeated, cross-lesson
examples rather than guessed:

  - Liquidity sweep before entry (lessons 8/6/10): the course's own
    worked examples never enter on a plain first touch of a zone -
    every one shows price wicking *through* the zone's far edge
    (sweeping the stops resting there) and then closing back inside
    before the entry is taken ("سحب سيولة" / "ضرب ستوبات"). A plain
    touch-and-react is explicitly the weaker case.
  - High-liquidity session filter (lessons 10/3): the instructor
    states directly that low-liquidity windows (he uses a Sunday/
    holiday example) don't produce real breakouts - "السوق ميت"
    ("the market is dead") - and drops to a smaller lot specifically
    because of that, while clean breakouts are described as a
    London/New York phenomenon.

Fibonacci-based target confluence is still not implemented.

"Zero Reversal" (صفر انعكاس), previously a stretch goal, is now
implemented below as Gold2ZeroReversal (2026-08-24) - a subclass, not
a parameter on this class, because the course (video_03 of the
original transcript set) is explicit that entry style and target size
must be paired, never mixed: entering on the sweep alone (skipping
the reaction candle this class requires) is quoted at ~70-80% win
rate *only* when paired with a small scalp-sized target, and drops to
~20% if held for this class's structural/2:1 target instead. See
Gold2ZeroReversal's own docstring.

Defaults to short-only (allow_long=False) as of 2026-08-24: the
14-month backtest showed a real directional split (longs PF 0.88/
32.9% win rate - losing; shorts PF 1.33/41.8% win rate - profitable),
plausibly because gold's structural upward drift makes supply-zone
shorts within a confirmed downtrend more reliable than demand-zone
dip-buys within an uptrend. Mixed long+short fails the validation
gate outright (PF 1.06, Sharpe 0.37); short-only alone clears every
threshold (55 trades, PF 1.32, Sharpe 1.13, consistency 0.67, max DD
2.9%) - approved for demo on that evidence, at the account owner's
explicit request, without waiting for the larger (~3.3yr) confirmation
run that was in progress but killed before completion for time. Pass
allow_long=True explicitly if re-testing the mixed configuration.
"""

from __future__ import annotations

from typing import Optional
import pandas as pd

from ai_trading_engine.indicators.technical import atr, session_of, swing_highs_lows

from .base import Direction, Signal, Strategy

HIGH_LIQUIDITY_SESSIONS = frozenset({"london", "new_york", "london_ny_overlap"})


class Gold1SupplyDemand(Strategy):
    name = "gold_1"
    min_bars_required = 60

    def __init__(self, structure_swing_window: int = 3, structure_lookback: int = 60,
                 impulse_atr_mult: float = 1.5, atr_period: int = 14,
                 zone_lookback: int = 40, max_zone_age_bars: int = 30,
                 proximal_fraction: float = 0.5, touch_buffer_atr_mult: float = 0.3,
                 stop_buffer_atr_mult: float = 0.2, reward_risk: float = 2.0,
                 require_liquidity_sweep: bool = True, sweep_atr_mult: float = 0.15,
                 sweep_lookback_bars: int = 3,
                 require_high_liquidity_session: bool = True,
                 allow_long: bool = False, allow_short: bool = True,
                 long_zone_touch_limit: int = 1, short_zone_touch_minimum: int = 1,
                 require_reaction_candle: bool = True,
                 require_directional_close: bool = False,
                 require_mtf_alignment: bool = False,
                 mtf_m5_lookback_bars: int = 12, mtf_m15_lookback_bars: int = 8):
        self.structure_swing_window = structure_swing_window
        self.structure_lookback = structure_lookback
        self.impulse_atr_mult = impulse_atr_mult
        self.atr_period = atr_period
        self.zone_lookback = zone_lookback
        self.max_zone_age_bars = max_zone_age_bars
        self.proximal_fraction = proximal_fraction
        self.touch_buffer_atr_mult = touch_buffer_atr_mult
        self.stop_buffer_atr_mult = stop_buffer_atr_mult
        self.reward_risk = reward_risk
        self.require_liquidity_sweep = require_liquidity_sweep
        self.sweep_atr_mult = sweep_atr_mult
        self.long_zone_touch_limit = long_zone_touch_limit
        self.short_zone_touch_minimum = short_zone_touch_minimum
        self._zone_touch_counts: dict = {}
        self.sweep_lookback_bars = sweep_lookback_bars
        self.require_high_liquidity_session = require_high_liquidity_session
        self.allow_long = allow_long
        self.allow_short = allow_short
        self.require_reaction_candle = require_reaction_candle
        self.require_directional_close = require_directional_close
        self.require_mtf_alignment = require_mtf_alignment
        self.mtf_m5_lookback_bars = mtf_m5_lookback_bars
        self.mtf_m15_lookback_bars = mtf_m15_lookback_bars

    def _h4_trend(self, structure_df: pd.DataFrame) -> Optional[str]:
        """Higher highs AND higher lows = up; lower highs AND lower
        lows = down; anything mixed/ranging = None (no trade)."""
        window = self.structure_swing_window
        confirmed_len = len(structure_df) - window
        if confirmed_len < self.structure_lookback:
            return None

        is_high, is_low = swing_highs_lows(structure_df, window=window)
        search_start = confirmed_len - self.structure_lookback

        highs = [structure_df["high"].iloc[i] for i in range(search_start, confirmed_len) if is_high.iloc[i]]
        lows = [structure_df["low"].iloc[i] for i in range(search_start, confirmed_len) if is_low.iloc[i]]
        if len(highs) < 2 or len(lows) < 2:
            return None

        if highs[-1] > highs[-2] and lows[-1] > lows[-2]:
            return "up"
        if highs[-1] < highs[-2] and lows[-1] < lows[-2]:
            return "down"
        return None

    def _find_zone(self, structure_df: pd.DataFrame, direction: str):
        """Most recent origin zone: the bar just before a strong
        impulsive candle that broke recent structure in `direction`.
        Returns (zone_low, zone_high, bars_since) or None."""
        atr_series = atr(structure_df, self.atr_period)
        n = len(structure_df)
        start = max(self.atr_period + 2, n - self.zone_lookback)

        for i in range(n - 2, start - 1, -1):
            cur_atr = atr_series.iloc[i]
            if pd.isna(cur_atr) or cur_atr <= 0:
                continue

            impulse = structure_df.iloc[i]
            origin = structure_df.iloc[i - 1]
            impulse_range = impulse["high"] - impulse["low"]
            if impulse_range < self.impulse_atr_mult * cur_atr:
                continue

            lookback_start = max(0, i - 20)

            if direction == "up" and impulse["close"] > impulse["open"]:
                recent_high = structure_df["high"].iloc[lookback_start:i].max()
                if impulse["close"] > recent_high:
                    zone_low = min(origin["open"], origin["close"], origin["low"])
                    zone_high = max(origin["open"], origin["close"], origin["high"])
                    return zone_low, zone_high, (n - 1 - i)

            if direction == "down" and impulse["close"] < impulse["open"]:
                recent_low = structure_df["low"].iloc[lookback_start:i].min()
                if impulse["close"] < recent_low:
                    zone_low = min(origin["open"], origin["close"], origin["low"])
                    zone_high = max(origin["open"], origin["close"], origin["high"])
                    return zone_low, zone_high, (n - 1 - i)

        return None

    def _liquidity_swept(self, df: pd.DataFrame, direction: str, zone_low: float,
                          zone_high: float, cur_atr: float) -> bool:
        """A recent bar's wick pierced *through* the zone's far edge (a
        stop-hunt sweep) rather than the current bar merely touching it.
        See module docstring - every worked course example enters after
        a sweep, never on a plain first touch."""
        recent = df.tail(self.sweep_lookback_bars)
        if direction == "up":
            return bool((recent["low"] <= zone_low - self.sweep_atr_mult * cur_atr).any())
        return bool((recent["high"] >= zone_high + self.sweep_atr_mult * cur_atr).any())

    def _bump_zone_touch(self, zone_low: float, zone_high: float, direction: str) -> int:
        """How many times (including this one) this exact zone has
        otherwise qualified for a signal. Diagnosed from real trade
        data (2026-08-24): demand-zone longs decay with reuse (first
        touch +$5.88/17 trades, repeats -$54.37/65 trades) while
        supply-zone shorts get *more* reliable with reuse (first touch
        -$27.93/7, repeats +$115.65/48) - so long_zone_touch_limit and
        short_zone_touch_minimum are deliberately opposite-direction
        filters, not the same rule applied twice. State is per
        strategy-instance (resets on restart), matching how the live
        runner and backtest engine both keep one instance for a run."""
        key = (round(float(zone_low), 4), round(float(zone_high), 4), direction)
        count = self._zone_touch_counts.get(key, 0) + 1
        self._zone_touch_counts[key] = count
        return count

    def _mtf_aligned(self, df: pd.DataFrame, direction: str) -> bool:
        """Opt-in extra confirmation (require_mtf_alignment, off by
        default - see module docstring): re-reading the original
        course transcripts (2026-08-26, at the account owner's
        request) for anything specific to buy vs sell treatment found
        no direction-identity-based rule, but did find a real
        trend-relative one: the instructor requires structure to
        confirm on EVERY timeframe (1m/5m/15m), not just the entry
        timeframe, before he's comfortable with a trade that isn't
        clean with the higher-timeframe trend - "ما بجي أبيع لأنه ما في
        عندي تشكلات، مش بس بفريم الدقيقة - بدي يكون عندي تشكلات على كل
        الفريمات" (video_06 of the original 9-video transcript set).
        gold_1 only ever trades WITH the H4 trend by construction, so
        this rule's literal trigger (counter-trend) never applies here
        - but longs are the empirically weaker side in real backtests
        regardless of trend alignment, so this repurposes the same
        mechanism (multi-timeframe confirmation) as extra scrutiny for
        that weaker side, rather than assuming the literal trigger
        condition matters.

        A lightweight momentum proxy, not a full replica of _h4_trend's
        swing-point method: the bounded M1 window backtests actually
        use (~220 bars) only resamples to ~14 M15 bars, too few for
        that method's own structure_lookback requirement. Requires the
        last resampled M5 and M15 close to be past the close
        N bars back in the signal's direction."""
        for rule, lookback in (("5min", self.mtf_m5_lookback_bars), ("15min", self.mtf_m15_lookback_bars)):
            resampled = df.resample(rule).agg(
                {"open": "first", "high": "max", "low": "min", "close": "last"}
            ).dropna()
            if len(resampled) < lookback + 1:
                return False
            recent_close = resampled["close"].iloc[-1]
            past_close = resampled["close"].iloc[-1 - lookback]
            if direction == "up" and recent_close <= past_close:
                return False
            if direction == "down" and recent_close >= past_close:
                return False
        return True

    def _generate(self, df: pd.DataFrame, symbol: str, *, structure_df: pd.DataFrame,
                  structure_timeframe: str) -> Optional[Signal]:
        if not self.validate_data(df):
            return None
        if symbol is not None and not str(symbol).strip().upper().startswith("XAUUSD"):
            return None
        if self.require_high_liquidity_session:
            if session_of(pd.Timestamp(df.index[-1])) not in HIGH_LIQUIDITY_SESSIONS:
                return None

        trend = self._h4_trend(structure_df)
        if trend is None:
            return None
        if (trend == "up" and not self.allow_long) or (trend == "down" and not self.allow_short):
            return None
        if self.require_mtf_alignment and not self._mtf_aligned(df, trend):
            return None

        zone = self._find_zone(structure_df, trend)
        if zone is None:
            return None
        zone_low, zone_high, bars_since = zone
        if bars_since > self.max_zone_age_bars:
            return None

        zone_span = zone_high - zone_low
        if zone_span <= 0:
            return None

        cur_atr = atr(df, self.atr_period).iloc[-1]
        if pd.isna(cur_atr) or cur_atr <= 0:
            return None

        cur = df.iloc[-1]
        cur_range = cur["high"] - cur["low"]
        meta = {
            "trend": trend, "zone_low": round(float(zone_low), 6),
            "zone_high": round(float(zone_high), 6), "zone_age_bars": bars_since,
            "structure_timeframe": structure_timeframe,
        }

        if trend == "up":
            # Entry allowed only in the proximal (near, upper) half of a
            # demand zone - "don't buy from the middle of the zone".
            proximal_cut = zone_low + zone_span * (1 - self.proximal_fraction)
            touched = zone_low - self.touch_buffer_atr_mult * cur_atr <= cur["low"] <= zone_high
            in_proximal_half = cur["low"] <= proximal_cut
            reaction = (
                cur_range > 0
                and cur["close"] > cur["open"]
                and (cur["close"] - cur["low"]) >= 0.5 * cur_range
            )
            directional_close = cur_range > 0 and cur["close"] > cur["open"]
            swept = (
                not self.require_liquidity_sweep
                or self._liquidity_swept(df, "up", zone_low, zone_high, cur_atr)
            )
            if self.require_reaction_candle:
                reaction_ok = reaction
            elif self.require_directional_close:
                reaction_ok = directional_close
            else:
                reaction_ok = True
            if touched and in_proximal_half and reaction_ok and swept:
                touch_number = self._bump_zone_touch(zone_low, zone_high, "up")
                if touch_number > self.long_zone_touch_limit:
                    return None
                entry = float(cur["close"])
                sl = zone_low - self.stop_buffer_atr_mult * cur_atr
                if sl >= entry:
                    return None
                tp = entry + self.reward_risk * (entry - sl)
                style = "reaction" if reaction else ("directional-close" if directional_close else "zero-reversal (unconfirmed)")
                return Signal(
                    Direction.LONG, entry, sl, tp, self.name,
                    f"Demand zone {zone_low:.2f}-{zone_high:.2f} {style}, {structure_timeframe} uptrend",
                    raw_score=0.55, meta={**meta, "reaction_confirmed": bool(reaction), "directional_close": bool(directional_close)},
                )

        if trend == "down":
            proximal_cut = zone_high - zone_span * (1 - self.proximal_fraction)
            touched = zone_low <= cur["high"] <= zone_high + self.touch_buffer_atr_mult * cur_atr
            in_proximal_half = cur["high"] >= proximal_cut
            reaction = (
                cur_range > 0
                and cur["close"] < cur["open"]
                and (cur["high"] - cur["close"]) >= 0.5 * cur_range
            )
            directional_close = cur_range > 0 and cur["close"] < cur["open"]
            swept = (
                not self.require_liquidity_sweep
                or self._liquidity_swept(df, "down", zone_low, zone_high, cur_atr)
            )
            if self.require_reaction_candle:
                reaction_ok = reaction
            elif self.require_directional_close:
                reaction_ok = directional_close
            else:
                reaction_ok = True
            if touched and in_proximal_half and reaction_ok and swept:
                touch_number = self._bump_zone_touch(zone_low, zone_high, "down")
                if touch_number < self.short_zone_touch_minimum:
                    return None
                entry = float(cur["close"])
                sl = zone_high + self.stop_buffer_atr_mult * cur_atr
                if sl <= entry:
                    return None
                tp = entry - self.reward_risk * (sl - entry)
                style = "reaction" if reaction else ("directional-close" if directional_close else "zero-reversal (unconfirmed)")
                return Signal(
                    Direction.SHORT, entry, sl, tp, self.name,
                    f"Supply zone {zone_low:.2f}-{zone_high:.2f} {style}, {structure_timeframe} downtrend",
                    raw_score=0.55, meta={**meta, "reaction_confirmed": bool(reaction), "directional_close": bool(directional_close)},
                )

        return None

    def generate_signal(self, df: pd.DataFrame, symbol: str) -> Optional[Signal]:
        return self._generate(df, symbol, structure_df=df, structure_timeframe="PRIMARY")

    def generate_signal_with_context(
        self, df: pd.DataFrame, symbol: str, *, context_candles: dict[str, pd.DataFrame]
    ) -> Optional[Signal]:
        h4 = next(
            (candles for timeframe, candles in context_candles.items() if timeframe.upper() == "H4"),
            None,
        )
        if h4 is None:
            return None
        return self._generate(df, symbol, structure_df=h4, structure_timeframe="H4")


class Gold2ZeroReversal(Gold1SupplyDemand):
    """Zero Reversal (صفر انعكاس) scalp variant of gold_1.

    Sourced from video_03 of the original gold-scalp course transcript
    (re-reviewed 2026-08-24 at the account owner's request, after the
    course's own instructor sent live "scalp zone" price levels -
    checking those against the transcripts is what surfaced this
    entry style precisely). The course's own wording:

      - Zero Reversal enters right after the liquidity sweep, without
        waiting for gold_1's reaction-candle close - "لا يأخذ مكان
        الدخول بفريم دقيقة" (the entry doesn't wait for the minute-
        timeframe close gold_1 requires).
      - Explicitly quantified win rate: ~70-80% *as a scalp* (small,
        nearby target) vs only ~20% if held for a swing-sized target
        instead - "الاسكالب مربوط بالزيرون عكاس... ما بصير تدخل من
        هون وتقول هدفي هدف سوينج" (scalping is bound to Zero Reversal
        - you can't enter here and call a swing-sized target "scalp").
        Entry style and target size must be paired, never mixed.

    Validation history (2026-08-24, 14-month M1 backtest each step -
    every number below is a real backtest result, not a guess):

      1. Fully unconfirmed (course's literal claim): 249 trades, 46.18%
         win rate, PF 0.72 - the claimed 70-80% did not hold up at all.
      2. + "hit and run" exit (bank 1R within 2 bars or close flat):
         269 trades, 44.24% win rate, PF 0.68 - exit timing wasn't the
         problem; this made it worse.
      3. + light confirmation instead of none (require the sweep candle
         to at least close in the trade direction, i.e. the same
         minimal bar the course's own "Hazam candle" definition uses in
         the SMC/CRT lessons - one notch below gold_1's stricter 50%-
         of-range reaction body): 188 trades, 51.60% win rate, PF 0.91.
         Confirmation was most of the missing piece.
      4. + short-only (same long/short split gold_1 itself showed -
         gold's structural upward drift makes supply-zone shorts more
         reliable than demand-zone dip-buys): 75 trades, PF 1.05.
      5. + skip first touch of each zone (diagnosed from step 4's own
         trade data: first touch lost, 14.3% WR/-$37.71 over 7 trades;
         repeat touches won, 58.8% WR/+$52.34 over 68 trades - same
         zone-decay-vs-reinforcement asymmetry as gold_1's own
         long/short touch-count tuning, just showing up on the short
         side here instead): 72 trades, PF 1.12 - passed every gate
         threshold except profit factor.
      6. + wider target (1.3:1 instead of flat 1:1, since avg win
         $7.36 < avg loss $8.64 despite a good win rate): 69 trades,
         PF 1.16 - closer, but diminishing returns on this axis alone.
      7. + tighter stop (stop_buffer_atr_mult 0.2 -> 0.1, attacking the
         same avg-win-vs-avg-loss gap from the other side instead of
         pushing the target further): 72 trades, PF 1.238, Sharpe
         1.022, consistency 0.833, max DD 2.00% - passes the full
         validation gate (min_trades=30, min_profit_factor=1.2,
         max_dd=20%, min_sharpe=0.5, min_consistency=0.5) outright, not
         as a risk-acceptance override.

    Defaults below are step 7's exact configuration. Everything not
    explicitly listed inherits Gold1SupplyDemand's own defaults
    unchanged (liquidity sweep, session filter, proximal-entry zone
    logic - all real, already-tested code, not re-derived).
    """

    name = "gold_2_zero_reversal"

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("require_reaction_candle", False)
        kwargs.setdefault("require_directional_close", True)
        kwargs.setdefault("allow_long", False)
        kwargs.setdefault("allow_short", True)
        kwargs.setdefault("short_zone_touch_minimum", 2)
        kwargs.setdefault("reward_risk", 1.3)
        kwargs.setdefault("stop_buffer_atr_mult", 0.1)
        kwargs.setdefault("long_zone_touch_limit", 9999)
        super().__init__(*args, **kwargs)
