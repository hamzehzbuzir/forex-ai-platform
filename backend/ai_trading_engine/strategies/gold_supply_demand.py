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

Fibonacci-based target confluence and the separate, ~50%-win-rate
"Zero Reversal" (صفر انعكاس) early-entry style are still not
implemented - the course frames Zero Reversal as a deliberately
lower-probability *alternative* entry, not a refinement of the
confirmed-reaction entry this class already uses, so it isn't an
obvious fix for the confirmed-entry backtest's problems and would
add a second, differently-risky code path. Left as a stretch goal.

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
                 long_zone_touch_limit: int = 1, short_zone_touch_minimum: int = 1):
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
            swept = (
                not self.require_liquidity_sweep
                or self._liquidity_swept(df, "up", zone_low, zone_high, cur_atr)
            )
            if touched and in_proximal_half and reaction and swept:
                touch_number = self._bump_zone_touch(zone_low, zone_high, "up")
                if touch_number > self.long_zone_touch_limit:
                    return None
                entry = float(cur["close"])
                sl = zone_low - self.stop_buffer_atr_mult * cur_atr
                if sl >= entry:
                    return None
                tp = entry + self.reward_risk * (entry - sl)
                return Signal(
                    Direction.LONG, entry, sl, tp, self.name,
                    f"Demand zone {zone_low:.2f}-{zone_high:.2f} reaction, {structure_timeframe} uptrend",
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
            swept = (
                not self.require_liquidity_sweep
                or self._liquidity_swept(df, "down", zone_low, zone_high, cur_atr)
            )
            if touched and in_proximal_half and reaction and swept:
                touch_number = self._bump_zone_touch(zone_low, zone_high, "down")
                if touch_number < self.short_zone_touch_minimum:
                    return None
                entry = float(cur["close"])
                sl = zone_high + self.stop_buffer_atr_mult * cur_atr
                if sl <= entry:
                    return None
                tp = entry - self.reward_risk * (sl - entry)
                return Signal(
                    Direction.SHORT, entry, sl, tp, self.name,
                    f"Supply zone {zone_low:.2f}-{zone_high:.2f} reaction, {structure_timeframe} downtrend",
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
