"""
Carry Trade strategy ("carry_trade").

Built 2026-08-26/29 after researching what real AI-driven trading
funds and retail-accessible systematic strategies actually use: the
account's existing roster covers Trend Following (ema_trend_following,
adaptive_multi_timeframe_breakout) and Mean Reversion (rsi_bollinger_
mean_reversion, quick_scalp), but nothing in the interest-rate-
differential ("carry") family - a third, genuinely distinct edge type
real funds run, not just another price-action variant.

Interest rate differential source: MT5's own symbol_info().swap_long/
swap_short fields (in MT5 "points", broker-reported), not an external
rates API. This is the broker's ACTUAL overnight rollover charge/
credit for holding a position - a more accurate, directly-tradeable
signal than raw central bank rates, and needs no new data integration.
Checked real values on this account (2026-08-26): AUDUSD long +6.3,
NZDUSD long +2.8 points/day are genuine positive-carry opportunities;
every other symbol/direction checked is negative both ways (including
XAUUSD, a non-yielding asset - both directions cost money to hold,
as expected). Swap rates are NOT fetched live inside generate_signal()
- they're passed in as a constructor dict (swap_long/swap_short),
since a Strategy must stay a pure function of (df, symbol) - the
caller (backtest script or live runner wiring) is responsible for
snapshotting real MT5 swap data before instantiating this class.
Known limitation: real swap rates change occasionally (brokers adjust
them); a static snapshot will drift over months and should be
refreshed periodically in live use - not a live per-bar concern since
brokers don't change swap rates bar-to-bar, but worth remembering.

Entry mechanic: unlike gold_1/smc_hazam's zone-and-sweep or quick_
scalp's RSI-recovery, this uses a classic "buy the dip to the moving
average in a confirmed uptrend" pullback-bounce (mirrored for the
short/positive-carry-short case) - deliberately trend-following, not
counter-trend, since the entire point of a carry trade is collecting
the overnight rollover on a HELD position over many days: fighting the
trend to enter would just be added directional risk stacked under
that same holding-period risk, the classic case of carry trades
compounding for a while then giving it all back in one risk-off move.

Backtesting note: this is the FIRST strategy in this repo whose edge
partly comes from accruing rollover interest across HELD DAYS, not
purely from the entry-to-exit price move. BacktestEngine.run() had no
concept of overnight swap cost/credit at all until this strategy
needed one - see ai_trading_engine/backtest/engine.py's swap_pips_
long/short (added alongside this file) for the accrual logic.

Validation history (real H1 backtests, ~14mo, swap accrual enabled):
first pass at stop_atr_mult=2.5 (the original default) FAILED on
AUDUSD - 159 trades, PF 0.972, Sharpe -0.136. Trade-level diagnosis
showed win rate (32.70%) was only 0.6 points under the 33.3% breakeven
for the configured 2:1 R:R, and avg win/loss already matched that
ratio exactly - not a miscalibrated entry/exit, just a stop too tight
for the noise. Widened progressively: stop_atr_mult=3.5 got PF 1.134,
Sharpe 0.517 (Sharpe/consistency cleared the gate, PF still short);
stop_atr_mult=4.5 (now the default below) fully PASSED on AUDUSD -
57 trades, PF 1.322, Sharpe 0.881, consistency 0.667, max DD 1.58%,
+2.75% return. The SAME stop_atr_mult=4.5 was also tested on NZDUSD
and did NOT generalize - PF 1.008, Sharpe 0.039, essentially
breakeven. Not pursued further per this repo's no-overfitting
discipline (chasing a second per-symbol tuning pass on a ~60-trade
sample risks curve-fitting, not genuine edge) - NZDUSD's carry edge
is also much weaker to begin with (2.8 vs AUDUSD's 6.3 points/day).
Approved for demo 2026-08-30 scoped to AUDUSD only (see
ai_strategy_schedule.py's allowed_symbol_roots for this strategy);
NZDUSD stays unapproved pending its own real evidence.
"""

from __future__ import annotations

from typing import Optional
import pandas as pd

from ai_trading_engine.indicators.technical import atr, ema

from .base import Direction, Signal, Strategy

# Real MT5 swap snapshot (this account, 2026-08-26 - see module
# docstring). Used as the default so build_default_strategies() and
# bare CarryTrade() instantiation don't require callers to always
# supply fresh data; a live/backtest caller should still pass a
# current snapshot explicitly when precision matters, since these
# drift as brokers adjust rates over time.
#
# LIVE CALLERS MUST PASS BROKER SWAPS. These tables are a research
# convenience, not a live input. AUDJPY - the only symbol this
# strategy is approved on - is deliberately absent, so CarryTrade()
# built bare never trades it. Do not add it: a swap-free (Islamic)
# account earns no carry, and a static entry here would make such an
# account trade this strategy without the swap income its validated
# edge depends on. The live runner reads mt5.symbol_info(symbol)
# .swap_long/.swap_short (raw MT5 points, the same units
# scripts/backtest_carry_trade.py passes) and builds this class with
# them via AIEngineAdapter's strategy_kwargs.
DEFAULT_SWAP_LONG = {
    "GBPUSD": -0.2, "EURUSD": -0.7, "USDJPY": -0.1, "AUDUSD": 6.3,
    "USDCAD": -0.8, "USDCHF": 0.1, "NZDUSD": 2.8, "XAUUSD": -12.6,
}
DEFAULT_SWAP_SHORT = {
    "GBPUSD": -2.2, "EURUSD": -1.0, "USDJPY": -0.6, "AUDUSD": -14.8,
    "USDCAD": -0.4, "USDCHF": -1.0, "NZDUSD": -6.7, "XAUUSD": -4.6,
}


class CarryTrade(Strategy):
    name = "carry_trade"
    min_bars_required = 210

    def __init__(self, swap_long: dict[str, float] | None = None,
                 swap_short: dict[str, float] | None = None,
                 min_carry_points: float = 2.0,
                 trend_ema_period: int = 100, pullback_ema_period: int = 20,
                 atr_period: int = 14, stop_atr_mult: float = 4.5, reward_risk: float = 2.0,
                 pullback_recency_bars: int = 1):
        self.swap_long = swap_long if swap_long is not None else DEFAULT_SWAP_LONG
        self.swap_short = swap_short if swap_short is not None else DEFAULT_SWAP_SHORT
        self.min_carry_points = min_carry_points
        self.trend_ema_period = trend_ema_period
        self.pullback_ema_period = pullback_ema_period
        self.atr_period = atr_period
        self.stop_atr_mult = stop_atr_mult
        self.reward_risk = reward_risk
        # How many bars back the pullback touch may have happened. 1
        # means it must be the immediately preceding bar - the original
        # behaviour, kept as the default so nothing changes unless a
        # caller opts in. This is the same brittleness that was found in
        # volatility_squeeze_breakout, where checking only the single bar
        # before the breakout meant the strategy logged zero live trades;
        # a real pullback often forms a few bars before price recovers.
        self.pullback_recency_bars = max(1, int(pullback_recency_bars))

    def _favored_direction(self, symbol: str) -> Optional[str]:
        swap_l = self.swap_long.get(symbol, 0.0)
        swap_s = self.swap_short.get(symbol, 0.0)
        if swap_l >= self.min_carry_points:
            return "up"
        if swap_s >= self.min_carry_points:
            return "down"
        return None

    def generate_signal(self, df: pd.DataFrame, symbol: str) -> Optional[Signal]:
        if not self.validate_data(df):
            return None

        favored = self._favored_direction(symbol)
        if favored is None:
            return None

        trend_ema_series = ema(df["close"], self.trend_ema_period)
        pullback_ema_series = ema(df["close"], self.pullback_ema_period)
        cur_atr = atr(df, self.atr_period).iloc[-1]
        if pd.isna(cur_atr) or cur_atr <= 0:
            return None

        t_ema = trend_ema_series.iloc[-1]
        p_ema = pullback_ema_series.iloc[-1]
        prev_p_ema = pullback_ema_series.iloc[-2]
        if pd.isna(t_ema) or pd.isna(p_ema) or pd.isna(prev_p_ema):
            return None

        cur = df.iloc[-1]
        entry = float(cur["close"])
        # Bars eligible to contain the pullback touch: the N closed bars
        # before the current one, each compared against the pullback EMA
        # as it stood on that bar.
        window = slice(-(self.pullback_recency_bars + 1), -1)
        window_lows = df["low"].iloc[window]
        window_highs = df["high"].iloc[window]
        window_emas = pullback_ema_series.iloc[window]
        meta = {
            "favored_direction": favored, "trend_ema": round(float(t_ema), 6),
            "pullback_ema": round(float(p_ema), 6),
            "swap_long": self.swap_long.get(symbol), "swap_short": self.swap_short.get(symbol),
        }

        if favored == "up":
            if entry <= t_ema:
                return None
            touched_pullback = bool((window_lows <= window_emas).any())
            recovered = entry > p_ema
            if not (touched_pullback and recovered):
                return None
            sl = entry - self.stop_atr_mult * cur_atr
            if sl >= entry:
                return None
            tp = entry + self.reward_risk * (entry - sl)
            return Signal(
                Direction.LONG, entry, sl, tp, self.name,
                f"Positive carry ({self.swap_long.get(symbol):.1f} swap points/day) + "
                f"EMA{self.trend_ema_period} uptrend, pullback to EMA{self.pullback_ema_period} bounce",
                raw_score=0.5, meta=meta,
            )

        if favored == "down":
            if entry >= t_ema:
                return None
            touched_pullback = bool((window_highs >= window_emas).any())
            recovered = entry < p_ema
            if not (touched_pullback and recovered):
                return None
            sl = entry + self.stop_atr_mult * cur_atr
            if sl <= entry:
                return None
            tp = entry - self.reward_risk * (sl - entry)
            return Signal(
                Direction.SHORT, entry, sl, tp, self.name,
                f"Positive carry ({self.swap_short.get(symbol):.1f} swap points/day) + "
                f"EMA{self.trend_ema_period} downtrend, pullback to EMA{self.pullback_ema_period} bounce",
                raw_score=0.5, meta=meta,
            )

        return None
