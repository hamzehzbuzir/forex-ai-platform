"""
SMC + Hazam Candle strategy ("smc_hazam").

Sourced from transcribing and reading an 11-video course (2026-08-24/25)
covering three named concepts - SMC, CRT, and "شمعة الهزام" (the "Hazam
candle") - that a dedicated research pass confirmed the instructor
treats as ONE integrated system, not three standalone strategies, from
his own repeated, explicit cross-references (e.g. "this red candle IS
the Order Block... it's the same thing as the Hazam candle, it IS it" -
video_03; "the candle that actually gets you the profit is the
entry-confirmation candle [Hazam]" - video_01, the opening of the
whole course). SMC locates *where* structure breaks happen; the Hazam
candle is the universal entry-trigger used inside whatever zone
structure produces. This class implements that combination. CRT (a
session-timed alternative zone-finding method covered in the same
course) is not implemented here - see the module's own docstring
below for status.

Market structure / "Inducement" mechanic - verified, not guessed
------------------------------------------------------------------
A second, mechanically-precise transcript pass flagged the exact
timing of the "Inducement" (انديوسمنت / IND) rule as genuinely
ambiguous from audio alone (ASR transcripts can't see what the
instructor is pointing at on his chart). Rather than guess, the
account owner's own workflow ("if we need to understand something we
go check the video") was followed literally: frames were extracted
directly from the source video (video_02 / "الدرس 2 من استراتيجية
smc.mp4", ~1483-1522s) and read visually. The instructor's own drawn
diagram on that chart shows, unambiguously:

  1. An impulsive up-move breaks a recent high (labelled "استمرار
     الاتجاه" / trend continuation - i.e. BOS). This break is only a
     *candidate* structure point so far.
  2. Price later reverses and a subsequent candle's WICK sweeps below
     the low of the candle immediately preceding that impulsive move
     (the origin/Order-Block candle) - labelled "IND" on his chart.
     This sweep is what *confirms* the candidate as valid structure.
     Wick-only; no body close required for this confirmation step
     (it's a stop-hunt, not a break).
  3. If price later closes (candle BODY, not wick - confirmed
     separately and repeatedly, e.g. "does the wick count as breaking
     trend? No. The break must come with a close" - video_01)
     beyond that same swept level, that is a change of direction
     ("تغيير الاتجاه" / CHoCH) - labelled on the same chart, at the
     same price level the IND sweep touched.

Rather than hand-build a separate multi-state BOS/CHoCH state machine,
this is implemented as a single backward scan for "the most recent
INDUCEMENT-CONFIRMED impulsive origin zone, in whichever direction" -
see _confirmed_structure() below. This collapses BOS and CHoCH into
one primitive deliberately: both are just "a new confirmed impulsive
break," and which label applies depends only on whether that break's
direction matches the previous one - the label itself has no separate
detection logic in the source material once you have the confirmed
break. This also means the origin-candle/zone/liquidity-sweep/
proximal-entry machinery already built and validated for gold_1
(ai_trading_engine/strategies/gold_supply_demand.py) is directly
reusable here almost unchanged - unsurprising, since "Order Block"
being literally the same thing as "Hazam candle" was the whole
premise for building this as a sibling class rather than a fresh
design. See gold_supply_demand.py's own docstring/module for the
already-proven entry/stop/target mechanics this borrows.

Differences from gold_1's own trend/zone logic (gold_supply_demand.py):
  - gold_1's _h4_trend() checks 2 consecutive swing highs/lows for a
    simple "higher-high-and-higher-low" pattern, with no inducement
    confirmation step at all. This class's _confirmed_structure()
    requires the inducement wick-sweep before a break counts,
    matching what this specific course actually teaches.
  - gold_1 is hardcoded to XAUUSD only. This class has no symbol
    restriction - the account owner explicitly asked this strategy be
    tested across multiple symbols (gold, USDJPY, and others), not
    just gold, since nothing in the SMC/Hazam course material is
    gold-specific the way the original gold-scalp course was.

Not yet implemented / honest gaps (matching gold_1's own precedent of
stating gaps plainly rather than silently improvising):
  - Target is a fixed reward:risk multiple of the stop distance, not
    the transcript's actual rule ("target the opposing prior
    structure point"). Same simplification gold_1 already makes.
  - CRT (the session-timed reference-candle zone-finding method) is
    not implemented in this class - it uses a fundamentally different
    zone-finding mechanism (fixed NY-timezone reference hours +
    wick-sweep-and-close-back-inside "manipulation" + lower-timeframe
    confirmation) than the impulsive-break-plus-inducement mechanism
    here, and was deliberately left for a follow-up class once this
    one has real validation evidence, per the session's established
    "one real, working piece at a time" discipline.
  - Minimum RR = 1:1 is stated by the instructor as a floor, not a
    target formula - reward_risk here defaults to 2.0 (same as
    gold_1) as a starting point for backtesting, not a transcript-
    sourced number.

First real multi-symbol backtest (2026-08-25/26, 14mo M1 each, 400k
bars): failed the gate on all 5 symbols tested - XAUUSD (315 trades,
PF 0.91, -4.76% return), USDJPY (239, PF 0.337, -23.76%), EURUSD (322,
PF 0.282, -34.29%), GBPUSD (398, PF 0.361, -35.48%), AUDUSD (313,
PF 0.201, -35.32%). Investigating the USDJPY trades directly (not
guessing) surfaced a real mechanical bug, not just "the idea doesn't
work": when price is already hovering right at a zone's edge, entry
and the zone-based stop can end up only a couple of pips apart -
smaller than realistic spread+slippage cost alone, guaranteeing a
loss regardless of direction, and the same zone can then re-trigger
repeatedly (6 entries on one USDJPY zone within 20 minutes on
2025-08-19). This explains why the 4 FX pairs failed catastrophically
while XAUUSD (much larger absolute price units, so naturally wider
stops even from the same bug) only failed mildly - not a coincidence.
min_stop_atr_mult (added 2026-08-26) floors the stop distance in ATR
terms to fix this. Widens, never tightens, so it changes risk sizing
only, not which setups qualify.

A second real pattern in that same XAUUSD data (2026-08-26): 315
trades came from only 28 unique zones - one alone fired 44 times.
Win rate showed no clean trend by touch number (unlike gold_1's real
first-touch-vs-repeat asymmetry - checked directly, not assumed), but
61% of same-zone repeat trades landed within 30 minutes of the
previous one on that same zone - rapid-fire churn on a hovering
price, not a directional bias. zone_cooldown_minutes (added
2026-08-26, default 20) blocks a new signal on the same zone until
that cooldown elapses - see _zone_on_cooldown()'s own docstring.

Re-testing XAUUSD only next, since it was the mild failure closest to
passing - still RESEARCH status until that comes back with a real
result.
"""

from __future__ import annotations

from typing import Optional
import pandas as pd

from ai_trading_engine.indicators.technical import atr, session_of

from .base import Direction, Signal, Strategy

HIGH_LIQUIDITY_SESSIONS = frozenset({"london", "new_york", "london_ny_overlap"})


class SMCHazamCandle(Strategy):
    name = "smc_hazam"
    min_bars_required = 60

    def __init__(self, structure_lookback: int = 60, impulse_atr_mult: float = 1.5,
                 atr_period: int = 14, max_zone_age_bars: int = 30,
                 proximal_fraction: float = 0.5, touch_buffer_atr_mult: float = 0.3,
                 stop_buffer_atr_mult: float = 0.2, min_stop_atr_mult: float = 0.5,
                 reward_risk: float = 2.0,
                 require_liquidity_sweep: bool = True, sweep_atr_mult: float = 0.15,
                 sweep_lookback_bars: int = 3,
                 require_high_liquidity_session: bool = True,
                 allow_long: bool = True, allow_short: bool = True,
                 long_zone_touch_limit: int = 9999, short_zone_touch_minimum: int = 1,
                 zone_cooldown_minutes: float = 20.0,
                 require_reaction_candle: bool = False,
                 require_directional_close: bool = True):
        self.structure_lookback = structure_lookback
        self.impulse_atr_mult = impulse_atr_mult
        self.atr_period = atr_period
        self.max_zone_age_bars = max_zone_age_bars
        self.proximal_fraction = proximal_fraction
        self.touch_buffer_atr_mult = touch_buffer_atr_mult
        self.stop_buffer_atr_mult = stop_buffer_atr_mult
        self.min_stop_atr_mult = min_stop_atr_mult
        self.reward_risk = reward_risk
        self.require_liquidity_sweep = require_liquidity_sweep
        self.sweep_atr_mult = sweep_atr_mult
        self.sweep_lookback_bars = sweep_lookback_bars
        self.require_high_liquidity_session = require_high_liquidity_session
        self.allow_long = allow_long
        self.allow_short = allow_short
        self.long_zone_touch_limit = long_zone_touch_limit
        self.short_zone_touch_minimum = short_zone_touch_minimum
        self.zone_cooldown_minutes = zone_cooldown_minutes
        self._zone_touch_counts: dict = {}
        self._zone_last_signal_time: dict = {}
        self.require_reaction_candle = require_reaction_candle
        self.require_directional_close = require_directional_close

    def _confirmed_structure(self, structure_df: pd.DataFrame):
        """Most recent inducement-confirmed impulsive origin zone -
        see module docstring for the verified mechanic. Backward scan,
        same shape/style as gold_1's _find_zone(), extended with the
        forward-looking inducement-sweep check gold_1 doesn't have.
        Returns (direction, zone_low, zone_high, bars_since) or None."""
        atr_series = atr(structure_df, self.atr_period)
        n = len(structure_df)
        start = max(self.atr_period + 2, n - self.structure_lookback)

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
            later = structure_df.iloc[i + 1:]

            if impulse["close"] > impulse["open"]:
                recent_high = structure_df["high"].iloc[lookback_start:i].max()
                if impulse["close"] > recent_high and bool((later["low"] < origin["low"]).any()):
                    zone_low = min(origin["open"], origin["close"], origin["low"])
                    zone_high = max(origin["open"], origin["close"], origin["high"])
                    return "up", zone_low, zone_high, (n - 1 - i)

            if impulse["close"] < impulse["open"]:
                recent_low = structure_df["low"].iloc[lookback_start:i].min()
                if impulse["close"] < recent_low and bool((later["high"] > origin["high"]).any()):
                    zone_low = min(origin["open"], origin["close"], origin["low"])
                    zone_high = max(origin["open"], origin["close"], origin["high"])
                    return "down", zone_low, zone_high, (n - 1 - i)

        return None

    def _liquidity_swept(self, df: pd.DataFrame, direction: str, zone_low: float,
                          zone_high: float, cur_atr: float) -> bool:
        recent = df.tail(self.sweep_lookback_bars)
        if direction == "up":
            return bool((recent["low"] <= zone_low - self.sweep_atr_mult * cur_atr).any())
        return bool((recent["high"] >= zone_high + self.sweep_atr_mult * cur_atr).any())

    def _bump_zone_touch(self, zone_low: float, zone_high: float, direction: str) -> int:
        key = (round(float(zone_low), 4), round(float(zone_high), 4), direction)
        count = self._zone_touch_counts.get(key, 0) + 1
        self._zone_touch_counts[key] = count
        return count

    def _zone_on_cooldown(self, zone_low: float, zone_high: float, direction: str,
                           now: pd.Timestamp) -> bool:
        """Diagnosed 2026-08-26 from real XAUUSD trade data: 315 trades
        came from only 28 unique zones (one alone fired 44 times), with
        61% of same-zone repeat trades landing within 30 minutes of the
        previous one - rapid-fire churn on a hovering price, not a
        directional touch-count pattern (win rate showed no clean trend
        by touch number, unlike gold_1's real asymmetry). A simple
        cooldown between signals on the same zone directly targets
        that churn instead of guessing a "good" touch number."""
        key = (round(float(zone_low), 4), round(float(zone_high), 4), direction)
        last = self._zone_last_signal_time.get(key)
        if last is not None and (now - last) < pd.Timedelta(minutes=self.zone_cooldown_minutes):
            return True
        self._zone_last_signal_time[key] = now
        return False

    def _generate(self, df: pd.DataFrame, symbol: str, *, structure_df: pd.DataFrame,
                  structure_timeframe: str) -> Optional[Signal]:
        if not self.validate_data(df):
            return None
        if self.require_high_liquidity_session:
            if session_of(pd.Timestamp(df.index[-1])) not in HIGH_LIQUIDITY_SESSIONS:
                return None

        structure = self._confirmed_structure(structure_df)
        if structure is None:
            return None
        trend, zone_low, zone_high, bars_since = structure
        if (trend == "up" and not self.allow_long) or (trend == "down" and not self.allow_short):
            return None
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
                if self._zone_on_cooldown(zone_low, zone_high, "up", pd.Timestamp(df.index[-1])):
                    return None
                entry = float(cur["close"])
                sl = zone_low - self.stop_buffer_atr_mult * cur_atr
                # Floor the stop distance in ATR terms - diagnosed
                # 2026-08-26 from real USDJPY trade data: when price is
                # already hovering right at the zone edge, entry and
                # the zone-based stop can end up only a couple of pips
                # apart, smaller than realistic spread+slippage cost
                # alone, which guarantees a loss regardless of
                # direction. Widening (never tightening) to at least
                # min_stop_atr_mult*ATR keeps the same signals but
                # fixes the risk sizing.
                sl = min(sl, entry - self.min_stop_atr_mult * cur_atr)
                if sl >= entry:
                    return None
                tp = entry + self.reward_risk * (entry - sl)
                return Signal(
                    Direction.LONG, entry, sl, tp, self.name,
                    f"Confirmed demand OB/Hazam {zone_low:.5f}-{zone_high:.5f}, "
                    f"{structure_timeframe} structure up",
                    raw_score=0.55, meta=meta,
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
                if self._zone_on_cooldown(zone_low, zone_high, "down", pd.Timestamp(df.index[-1])):
                    return None
                entry = float(cur["close"])
                sl = zone_high + self.stop_buffer_atr_mult * cur_atr
                sl = max(sl, entry + self.min_stop_atr_mult * cur_atr)
                if sl <= entry:
                    return None
                tp = entry - self.reward_risk * (sl - entry)
                return Signal(
                    Direction.SHORT, entry, sl, tp, self.name,
                    f"Confirmed supply OB/Hazam {zone_low:.5f}-{zone_high:.5f}, "
                    f"{structure_timeframe} structure down",
                    raw_score=0.55, meta=meta,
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
