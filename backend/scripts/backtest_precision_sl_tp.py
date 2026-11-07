"""Validates the LIVE-ONLY SL/TP construction in app/services/precision_
sl_tp.py against real historical data, for every strategy that goes
through it - this had never been backtested at all before this script.

Why this exists (2026-09-02): the only two real live trades since the
runner restart (rsi_bollinger_mean_reversion/USDJPY, support_resistance_
rejection/USDCAD) both hit stop loss within under 2 minutes of entry,
with stop distances of 2.78 and 1.65 pips.

The gap this closes: every other backtest script in this repo (and
BacktestEngine.run() itself) takes a strategy's generate_signal() SL/TP
verbatim. But live, ai_demo_learning_runner.py's "PRECISION STRUCTURAL
PLAN" block (~line 1002) discards that SL/TP completely and rebuilds it
via build_precision_sl_tp_plan() - only `direction` survives from the
strategy. So a strategy "passing" a normal backtest says nothing about
the stop actually used live. Six of the nine currently-approved
strategies run through that path, and four of those six have no
documented backtest evidence of any kind.

This script reproduces the live sequence: strategy signal -> market
regime gate -> live ask/bid entry -> live zone-distance recheck (for
zone_confirmation strategies) -> build_precision_sl_tp_plan() on
trailing primary + context candles -> the runner's own MIN_RISK_REWARD
and MAX_SPREAD_STOP_FRACTION gates -> bar-by-bar forward walk to SL or
TP, no lookahead.

Known simplifications, both of which make this script's trade counts an
UPPER bound on what the live account would take:
  - strategies exposing generate_signal_with_context() (support_
    resistance_rejection, adaptive_multi_timeframe_breakout) are called
    through the plain generate_signal() base contract, so their live
    context-aware filtering is not reproduced;
  - the live account also allows only one open position per symbol
    across every strategy combined, and blocks all AI orders outright
    while any manual position is open. Neither is modelled here, since
    both depend on account state rather than on the strategy.

Variants:
  BASELINE  - production logic, unmodified
  --floor=N - floor total stop distance at N x the plan's own
              median_candle_range, applied only when the structural stop
              is tighter than that. Targets the "entry sitting on top of
              the structural extreme" failure mode without touching the
              module's documented "never widen SL" philosophy in general.
              (Tested at 1.0 on 2026-09-02: identical results to
              baseline for the M5 pair, because the structural stop was
              already wider than the floor in every sampled trade.)

Usage:
  python scripts/backtest_precision_sl_tp.py
  python scripts/backtest_precision_sl_tp.py --floor=1.0
  python scripts/backtest_precision_sl_tp.py --strategy=macd_momentum
  python scripts/backtest_precision_sl_tp.py --symbol=EURUSD
  python scripts/backtest_precision_sl_tp.py --strategy=macd_momentum --symbol=EURUSD \\
      --source dukascopy --start 2016-01-01 --end 2021-11-01   # Dukascopy candles, same logic

Context join: the default ("reference") hands build_precision_sl_tp_plan
every context bar that OPENED at or before the primary bar's open time,
which includes the still-forming context bar with its full future OHLC.
Live, the runner only ever reads closed candles (copy_rates_from_pos start
position 1), so --context-join=closed reproduces that instead. The default
is unchanged so earlier results stay reproducible.
"""

from __future__ import annotations

import sys
import time
from dataclasses import replace
from pathlib import Path

import MetaTrader5 as mt5
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.services.ai_strategy_schedule import STRATEGY_SCHEDULES, validate_live_zone_entry
from app.services.precision_sl_tp import build_precision_sl_tp_plan
from ai_trading_engine.indicators.technical import adx, atr
from ai_trading_engine.strategies.adaptive_multi_timeframe_breakout import (
    AdaptiveMultiTimeframeBreakout,
)
from ai_trading_engine.strategies.base import Direction
from ai_trading_engine.strategies.breakout import VolatilitySqueezeBreakout
from ai_trading_engine.strategies.mean_reversion import RsiBollingerMeanReversion
from ai_trading_engine.strategies.momentum import MacdMomentum
from ai_trading_engine.strategies.support_resistance import SupportResistanceRejection
from ai_trading_engine.strategies.trend_following import EmaTrendFollowing
from history_source import get_frames, parse_source_args

# Same constants as ai_demo_learning_runner.py (lines 198/200) - kept in
# sync deliberately so this reproduces the exact live gate sequence.
MIN_RISK_REWARD = 1.50
MAX_SPREAD_STOP_FRACTION = 0.15

PIP_SIZE = {"USDJPY": 0.01, "XAUUSD": 0.10}
DEFAULT_PIP_SIZE = 0.0001
# Real spreads read straight off this account's MT5 terminal on
# 2026-09-02, NOT estimates. The first version of this script assumed
# 1.5 pips for majors, which is 5-15x this broker's actual spread - that
# inflated SPREAD_TOO_LARGE rejections badly (it was the top rejection
# reason for 4 of 6 strategies) and biased the executed sample toward
# unusually wide-range bars. USDCAD read 0.0 while the market was closed,
# so it gets a conservative 0.2-pip floor rather than a literal zero.
ASSUMED_SPREAD_PIPS = {
    "EURUSD": 0.1,
    "GBPUSD": 0.1,
    "USDJPY": 0.3,
    "USDCAD": 0.2,
    "AUDUSD": 0.2,
    "XAUUSD": 4.5,
}
DEFAULT_SPREAD_PIPS = 0.5

# Bars pulled per primary timeframe, chosen so each covers a comparable
# stretch of real history (~7-14 months) without making the walk
# needlessly slow.
BAR_COUNT = {"M5": 60_000, "M15": 25_000, "H1": 10_000}
# Multiplies every BAR_COUNT entry, for re-checking a result on a much
# longer sample. Added 2026-09-07 after carry_trade's 14-month results
# (PF 1.32-2.04 across four symbols) collapsed to breakeven on ~4 years -
# three of the four had no real edge, one of them live at the time. A
# ~50-70 trade sample is not evidence, whatever the profit factor says.
BAR_MULTIPLIER = 1.0
MINUTES_PER_BAR = {"M5": 5, "M15": 15, "H1": 60}
# Context bar durations, for the closed-candle context join below.
CONTEXT_MINUTES = {"M15": 15, "H1": 60, "H4": 240}
CONTEXT_COUNT = 5_000
LOOKBACK = 60  # trailing candles handed to build_precision_sl_tp_plan (its own windows are <=40)
# generate_signal() recomputes indicators over its whole input each call,
# so feeding the full growing history turns this into an O(n^2) walk -
# that is why the first smoke-test run never finished. 400 bars is well
# past min_bars_required for every strategy here (210-260).
SIGNAL_WINDOW = 400

# (strategy instance, primary timeframe, context timeframe) - timeframes
# match app/services/ai_strategy_schedule.py's STRATEGY_SCHEDULES exactly.
STRATEGIES = {
    "rsi_bollinger_mean_reversion": (RsiBollingerMeanReversion(), "M5", "M15"),
    "support_resistance_rejection": (SupportResistanceRejection(), "M5", "H1"),
    "macd_momentum": (MacdMomentum(), "M15", "H1"),
    "volatility_squeeze_breakout": (VolatilitySqueezeBreakout(), "M15", "H1"),
    "ema_trend_following": (EmaTrendFollowing(), "H1", "H4"),
    "adaptive_multi_timeframe_breakout": (AdaptiveMultiTimeframeBreakout(), "H1", "H4"),
}

SYMBOLS = ["EURUSD", "GBPUSD", "USDJPY", "USDCAD", "AUDUSD", "XAUUSD"]
# Cross pairs, evaluated 2026-09-06 as candidates for widening the
# runner's watchlist. Every JPY-quoted pair needs the 0.01 pip size.
CROSS_SYMBOLS = ["EURJPY", "GBPJPY", "AUDJPY", "EURGBP", "EURAUD", "GBPAUD", "AUDCAD", "AUDNZD"]


ADX_TREND_THRESHOLD = 22.0
VOL_HIGH_PCT = 0.8
VOL_LOW_PCT = 0.2
REGIME_LOOKBACK = 250

# Data source (main() sets these from --source/--start/--end). MT5 unless
# asked otherwise; see history_source.py for the Dukascopy frame contract.
SOURCE = "mt5"
START: pd.Timestamp | None = None
END: pd.Timestamp | None = None
# Primary warm-up for Dukascopy runs: SIGNAL_WINDOW for the strategy slice
# plus enough bars for classify_series' ADX/ATR-rank to settle.
DUKASCOPY_PRIMARY_WARMUP = 3_000
CONTEXT_JOINS = ("reference", "closed")
CONTEXT_JOIN = "reference"


def rates_to_frame(rates) -> pd.DataFrame:
    frame = pd.DataFrame(rates)
    frame["timestamp"] = pd.to_datetime(frame["time"], unit="s", utc=True)
    return frame.set_index("timestamp").sort_index()


def classify_series(df: pd.DataFrame) -> pd.Series:
    """Vectorised RegimeClassifier, computed once for the whole series.

    Calling RegimeClassifier.classify() per signal recomputes four
    indicators over a 400-bar window every time; at ~40k signals per
    symbol that alone made a full sweep take over an hour and balloon to
    18GB. This is the same trick scripts/check_regime_distribution.py
    already uses: .rolling(lookback).rank(pct=True) is mathematically
    the "fraction of the trailing window <= current value" the real
    classifier computes, and the assignment order below reproduces its
    volatile-first priority. Still strictly trailing, so no lookahead.
    """
    adx_series = adx(df, 14)
    atr_series = atr(df, 14)
    atr_pct = atr_series.rolling(REGIME_LOOKBACK).rank(pct=True)

    regime = pd.Series("ranging", index=df.index)
    regime[atr_pct <= VOL_LOW_PCT] = "quiet"
    regime[adx_series >= ADX_TREND_THRESHOLD] = "trending"
    regime[atr_pct >= VOL_HIGH_PCT] = "volatile"  # last write wins, matching the real priority
    return regime


def context_join_shift(primary_tf: str, context_tf: str, join: str) -> pd.Timedelta:
    """Offset added to a primary bar's OPEN time before the context
    searchsorted(..., side="right"): context bars with open <= that moment
    are handed to the plan.

    "reference": shift 0, i.e. every context bar opened by the primary
    bar's open - including the still-forming one (its full OHLC is future
    data at decision time). "closed": shift = primary - context duration,
    i.e. context open + context duration <= primary open + primary
    duration - exactly the candles already closed when the primary bar
    closes, which is what the live runner reads.
    """
    if join == "reference":
        return pd.Timedelta(0)
    if join == "closed":
        return pd.Timedelta(minutes=MINUTES_PER_BAR[primary_tf] - CONTEXT_MINUTES[context_tf])
    raise ValueError(f"unknown context join {join!r}; use one of {CONTEXT_JOINS}")


def candles_from_df(df: pd.DataFrame) -> list[dict]:
    return df[["open", "high", "low", "close"]].to_dict("records")


def load_frames(symbol: str, primary_tf: str, context_tf: str):
    if SOURCE == "dukascopy":
        frames = get_frames(
            symbol, [primary_tf, context_tf], START, END,
            warmup_bars={primary_tf: DUKASCOPY_PRIMARY_WARMUP, context_tf: LOOKBACK + 10},
        )
        return frames[primary_tf], frames[context_tf]
    if not mt5.initialize():
        raise RuntimeError(f"MT5 initialize failed: {mt5.last_error()}")
    try:
        mt5.symbol_select(symbol, True)
        primary = rates_to_frame(
            mt5.copy_rates_from_pos(
                symbol, getattr(mt5, f"TIMEFRAME_{primary_tf}"), 0,
                int(BAR_COUNT[primary_tf] * BAR_MULTIPLIER)
            )
        )
        context = rates_to_frame(
            mt5.copy_rates_from_pos(
                symbol, getattr(mt5, f"TIMEFRAME_{context_tf}"), 0, CONTEXT_COUNT
            )
        )
    finally:
        mt5.shutdown()
    return primary, context


def run_symbol(
    symbol: str,
    strategy_name: str,
    floor_mult: float | None,
    max_stop: float | None = None,
    zone_mult: float | None = None,
    *,
    trade_start: pd.Timestamp | None = None,
    trade_end: pd.Timestamp | None = None,
    frames: tuple[pd.DataFrame, pd.DataFrame] | None = None,
    spread_pips: float | None = None,
) -> dict:
    """trade_start/trade_end (optional) bound the bars at which a NEW trade
    may be considered: earlier bars are warm-up only, and the walk stops at
    trade_end (an open trade still runs to its exit on later bars). frames
    and spread_pips let a caller supply its own (primary, context) candles
    and spread; all four default to this script's own behaviour."""
    strategy, primary_tf, context_tf = STRATEGIES[strategy_name]
    if frames is not None:
        primary, context = frames
    else:
        primary, context = load_frames(symbol, primary_tf, context_tf)

    empty = {"symbol": symbol, "strategy": strategy_name, "trades": [], "n_bars": 0}
    if primary is None or len(primary) == 0:
        return empty

    pip_size = 0.01 if symbol.upper().endswith("JPY") else PIP_SIZE.get(symbol, DEFAULT_PIP_SIZE)
    if spread_pips is None:
        spread_pips = ASSUMED_SPREAD_PIPS.get(symbol, DEFAULT_SPREAD_PIPS)
    spread_price = spread_pips * pip_size
    minutes_per_bar = MINUTES_PER_BAR[primary_tf]
    context_shift = context_join_shift(primary_tf, context_tf, CONTEXT_JOIN)

    min_bars = strategy.min_bars_required
    n = len(primary)
    trades: list[dict] = []
    # Where candidates die. Without this, a "0 trades" result is
    # ambiguous between "the strategy never signals" and "it signals
    # constantly but the precision plan rejects every one" - which are
    # completely different problems.
    counters: dict[str, int] = {
        "signals": 0,
        "regime_gate": 0,
        "zone_gate": 0,
        "rr_gate": 0,
        "spread_gate": 0,
        "no_exit": 0,
    }
    reject_reasons: dict[str, int] = {}

    schedule = STRATEGY_SCHEDULES[strategy_name]
    if zone_mult is not None and schedule.trigger_kind == "zone_confirmation":
        # The zone gate demands the live quote sit within
        # max_zone_distance_atr of the level. Measured 2026-09-06: that
        # is what makes zone_confirmation strategies take only entries
        # glued to the level, which in turn makes their structural stop
        # tiny (rsi_bollinger 6.4 pips avg, 32/51 losers dead inside 10
        # minutes; macd_momentum, not a zone strategy, averages 56 pips
        # and loses none that fast). This override tests whether
        # loosening it breaks that adverse selection.
        schedule = replace(schedule, max_zone_distance_atr=zone_mult)
    suitable = set(getattr(strategy, "suitable_regimes", ()) or ())

    # Everything below is precomputed once per symbol. The previous
    # version did all of this per candidate - per-signal regime
    # classification, a fresh .to_dict() per signal, and .iloc[j] row
    # access during the exit scan - which is what made a sweep take
    # over an hour.
    regimes = classify_series(primary).to_numpy() if suitable else None
    all_candles = primary[["open", "high", "low", "close"]].to_dict("records")
    highs = primary["high"].to_numpy()
    lows = primary["low"].to_numpy()
    closes = primary["close"].to_numpy()
    index = primary.index

    context_candles_all: list[dict] = []
    context_index = None
    if context is not None and len(context):
        context_candles_all = context[["open", "high", "low", "close"]].to_dict("records")
        context_index = context.index

    i = min_bars
    if trade_start is not None:
        i = max(i, int(index.searchsorted(trade_start, side="left")))
    stop_at = n - 1
    if trade_end is not None:
        stop_at = min(stop_at, int(index.searchsorted(trade_end, side="left")))
    while i < stop_at:
        df_slice = primary.iloc[max(0, i + 1 - SIGNAL_WINDOW) : i + 1]

        signal = strategy.generate_signal(df_slice, symbol)
        if signal is None:
            i += 1
            continue

        counters["signals"] += 1

        # Live, ai_engine_adapter.py classifies the regime BEFORE calling
        # generate_signal and skips the strategy entirely on a mismatch.
        # Checking it after the signal instead yields the identical trade
        # set, since both conditions have to hold either way - only the
        # "raw signals" counter reads differently.
        if regimes is not None and regimes[i] not in suitable:
            counters["regime_gate"] += 1
            i += 1
            continue

        direction = "long" if signal.direction == Direction.LONG else "short"
        half_spread = spread_price / 2.0
        entry = closes[i] + half_spread if direction == "long" else closes[i] - half_spread

        # Zone-confirmation strategies get re-checked against the live
        # quote: the zone has to still be within reach when the order is
        # actually about to go out. signal.meta carries exactly the
        # indicator values this needs (bb_lower/bb_upper/level + atr).
        zone_ok, _, _, _ = validate_live_zone_entry(
            schedule=schedule,
            direction=direction,
            indicators=signal.meta,
            live_entry=entry,
            spread_price=spread_price,
        )
        if not zone_ok:
            counters["zone_gate"] += 1
            i += 1
            continue

        context_candles: list[dict] = []
        if context_index is not None:
            # searchsorted instead of a boolean mask over the whole
            # context frame: same "everything at or before this bar"
            # slice, without rescanning it on every signal.
            cutoff = int(context_index.searchsorted(index[i] + context_shift, side="right"))
            if cutoff:
                context_candles = context_candles_all[max(0, cutoff - LOOKBACK) : cutoff]

        plan_kwargs = {}
        if max_stop is not None:
            plan_kwargs["max_stop_median_range"] = max_stop

        plan = build_precision_sl_tp_plan(
            strategy=strategy_name,
            direction=direction,
            entry=entry,
            primary_candles=all_candles[max(0, i + 1 - LOOKBACK) : i + 1],
            context_candles=context_candles,
            spread_price=spread_price,
            **plan_kwargs,
        )

        if not plan.accepted or plan.stop_loss is None or plan.take_profit is None:
            reject_reasons[plan.reason] = reject_reasons.get(plan.reason, 0) + 1
            i += 1
            continue

        sl = float(plan.stop_loss)
        tp = float(plan.take_profit)

        if floor_mult is not None and plan.median_candle_range:
            floor_distance = plan.median_candle_range * floor_mult
            if abs(entry - sl) < floor_distance:
                sl = entry - floor_distance if direction == "long" else entry + floor_distance

        risk = abs(entry - sl)
        reward = abs(tp - entry)
        if risk <= 0.0 or reward <= 0.0:
            i += 1
            continue

        rr = reward / risk
        if rr < MIN_RISK_REWARD:
            counters["rr_gate"] += 1
            i += 1
            continue
        if spread_price > 0.0 and (spread_price / risk) > MAX_SPREAD_STOP_FRACTION:
            counters["spread_gate"] += 1
            i += 1
            continue

        # Vectorised first-touch search over numpy slices. The row-at-a-
        # time pandas version this replaces was the single slowest part
        # of the whole sweep. Conservative tie-break preserved: a bar
        # spanning both levels counts as the stop.
        if direction == "long":
            sl_hits = np.flatnonzero(lows[i + 1 :] <= sl)
            tp_hits = np.flatnonzero(highs[i + 1 :] >= tp)
        else:
            sl_hits = np.flatnonzero(highs[i + 1 :] >= sl)
            tp_hits = np.flatnonzero(lows[i + 1 :] <= tp)

        first_sl = sl_hits[0] if sl_hits.size else None
        first_tp = tp_hits[0] if tp_hits.size else None

        if first_sl is None and first_tp is None:
            exit_idx, exit_reason = None, None
        elif first_tp is None or (first_sl is not None and first_sl <= first_tp):
            exit_idx, exit_reason = i + 1 + int(first_sl), "sl"
        else:
            exit_idx, exit_reason = i + 1 + int(first_tp), "tp"

        if exit_idx is None:
            counters["no_exit"] += 1
            i += 1
            continue

        trades.append(
            {
                "entry_time": df_slice.index[-1],
                "direction": direction,
                "risk_pips": risk / pip_size,
                "rr": rr,
                "exit_reason": exit_reason,
                "minutes_to_exit": (exit_idx - i) * minutes_per_bar,
                "r_multiple": rr if exit_reason == "tp" else -1.0,
                # Not used by this script's own summary; kept so callers
                # can re-price the trade (costs) and place it in time.
                "exit_time": index[exit_idx],
                "entry": entry,
                "stop_loss": sl,
                "take_profit": tp,
                "spread_price": spread_price,
            }
        )

        i = exit_idx + 1

    return {
        "symbol": symbol,
        "strategy": strategy_name,
        "trades": trades,
        "n_bars": n,
        "counters": counters,
        "reject_reasons": reject_reasons,
    }


def summarize(strategy_name: str, results: list[dict]) -> dict:
    all_trades = [t for r in results for t in r["trades"]]

    signals = sum(r["counters"]["signals"] for r in results)
    regime_gate = sum(r["counters"]["regime_gate"] for r in results)
    zone_gate = sum(r["counters"]["zone_gate"] for r in results)
    rr_gate = sum(r["counters"]["rr_gate"] for r in results)
    spread_gate = sum(r["counters"]["spread_gate"] for r in results)
    merged_rejects: dict[str, int] = {}
    for r in results:
        for reason, count in r["reject_reasons"].items():
            merged_rejects[reason] = merged_rejects.get(reason, 0) + count

    print(f"\n=== {strategy_name} ===")
    print(f"Raw strategy signals   : {signals}")
    if regime_gate or zone_gate:
        print(f"Rejected by live gates : regime={regime_gate}, zone distance={zone_gate}")
    if merged_rejects:
        top = sorted(merged_rejects.items(), key=lambda kv: -kv[1])
        print("Rejected by SL/TP plan : " + ", ".join(f"{k}={v}" for k, v in top))
    if rr_gate or spread_gate:
        print(f"Rejected post-plan     : RR<1.5={rr_gate}, spread/stop>15%={spread_gate}")
    print(f"Trades that executed   : {len(all_trades)}")

    if not all_trades:
        print("  (no trades - nothing to evaluate)")
        return {"strategy": strategy_name, "trades": 0, "signals": signals}

    wins = [t for t in all_trades if t["exit_reason"] == "tp"]
    losses = [t for t in all_trades if t["exit_reason"] == "sl"]
    gross_win = sum(t["r_multiple"] for t in wins)
    gross_loss = abs(sum(t["r_multiple"] for t in losses))
    pf = (gross_win / gross_loss) if gross_loss > 0 else float("inf")
    expectancy_r = sum(t["r_multiple"] for t in all_trades) / len(all_trades)

    print(f"Win rate       : {len(wins) / len(all_trades) * 100:.2f}%")
    print(f"Profit factor  : {pf:.3f}")
    print(f"Expectancy (R) : {expectancy_r:+.3f}")
    print(f"Avg risk (pips): {sum(t['risk_pips'] for t in all_trades) / len(all_trades):.2f}")
    print(f"Avg RR         : {sum(t['rr'] for t in all_trades) / len(all_trades):.2f}")
    if losses:
        quick = sum(1 for t in losses if t["minutes_to_exit"] <= 10)
        print(
            f"Avg minutes to stop-out: "
            f"{sum(t['minutes_to_exit'] for t in losses) / len(losses):.1f} "
            f"({quick}/{len(losses)} stopped within 10 min)"
        )
    return {
        "strategy": strategy_name,
        "trades": len(all_trades),
        "win_rate": len(wins) / len(all_trades) * 100,
        "pf": pf,
        "expectancy_r": expectancy_r,
    }


def main():
    global SOURCE, START, END, CONTEXT_JOIN
    args = sys.argv[1:]
    SOURCE, START, END = parse_source_args(args)
    for arg in args:
        if arg.startswith("--context-join="):
            CONTEXT_JOIN = arg.split("=", 1)[1]
            if CONTEXT_JOIN not in CONTEXT_JOINS:
                raise SystemExit(f"--context-join must be one of {CONTEXT_JOINS}")
    floor_mult = None
    max_stop = None
    zone_mult = None
    use_crosses = "--crosses" in args
    symbol_filter = None
    strategy_filter = None
    for arg in args:
        if arg.startswith("--floor="):
            floor_mult = float(arg.split("=", 1)[1])
        elif arg.startswith("--max-stop="):
            max_stop = float(arg.split("=", 1)[1])
        elif arg.startswith("--zone="):
            zone_mult = float(arg.split("=", 1)[1])
        elif arg.startswith("--bar-multiplier="):
            global BAR_MULTIPLIER
            BAR_MULTIPLIER = float(arg.split("=", 1)[1])
        elif arg.startswith("--symbol="):
            symbol_filter = arg.split("=", 1)[1]
        elif arg.startswith("--strategy="):
            strategy_filter = arg.split("=", 1)[1]

    parts = []
    if max_stop is not None:
        parts.append(f"max_stop_median_range={max_stop} (default 1.75)")
    if zone_mult is not None:
        parts.append(f"max_zone_distance_atr={zone_mult} (default 0.35)")
    if floor_mult is not None:
        parts.append(f"floor={floor_mult}x median range")
    label = " + ".join(parts) if parts else "BASELINE (production logic, unmodified)"
    print(f"Variant: {label}")
    window = f" {START:%Y-%m-%d} -> {END:%Y-%m-%d}" if SOURCE == "dukascopy" else ""
    print(f"Source: {SOURCE}{window} | context join: {CONTEXT_JOIN}")

    summaries = []
    for strategy_name in STRATEGIES:
        if strategy_filter and strategy_name != strategy_filter:
            continue
        primary_tf = STRATEGIES[strategy_name][1]
        print(f"\n--- {strategy_name} ({primary_tf}) ---")
        results = []
        for symbol in [symbol_filter] if symbol_filter else (CROSS_SYMBOLS if use_crosses else SYMBOLS):
            started = time.perf_counter()
            result = run_symbol(symbol, strategy_name, floor_mult, max_stop, zone_mult)
            print(
                f"  {symbol}: {len(result['trades'])} trades "
                f"from {result['n_bars']:,} {primary_tf} bars "
                f"({time.perf_counter() - started:.0f}s)"
            )
            results.append(result)
        summaries.append(summarize(strategy_name, results))

    print("\n\n================ SUMMARY ================")
    for s in summaries:
        if s["trades"] == 0:
            print(f"{s['strategy']:36s} | 0 trades")
        else:
            print(
                f"{s['strategy']:36s} | {s['trades']:4d} trades | "
                f"WR {s['win_rate']:5.1f}% | PF {s['pf']:5.3f} | "
                f"exp {s['expectancy_r']:+.3f}R"
            )


if __name__ == "__main__":
    main()
