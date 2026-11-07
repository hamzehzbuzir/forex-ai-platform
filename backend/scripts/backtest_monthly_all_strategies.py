"""Simulate ONE calendar month of live trading across every currently
APPROVED_FOR_DEMO strategy, on the runner's real symbol watchlist, to
answer a real product question: how many trades would a subscriber
actually see across the whole account in a month? Read-only MT5
history only - no order_check/order_send.

This is different from every other backtest script in this repo,
which tests ONE strategy on ONE symbol over its own full validation
window (usually ~14 months). Here the window is short (1 month,
matching the question actually being asked) but the SYMBOL x STRATEGY
grid is the full live roster, matching scripts/ai_demo_learning_runner.py's
SYMBOLS watchlist and each strategy's real schedule
(app/services/ai_strategy_schedule.py) as closely as a standalone
backtest reasonably can:

  - Strategies that only implement plain generate_signal() (verified
    by reading each file directly, not assumed from the schedule -
    ema_trend_following, macd_momentum, rsi_bollinger_mean_reversion,
    volatility_squeeze_breakout, fx_ema_rsi_atr_scalper) run straight
    through BacktestEngine with no context data, even though their
    schedule entries declare a context timeframe - that context is
    genuinely unused by the strategy's own logic (declared only to
    satisfy the schedule validator).
  - Strategies that implement generate_signal_with_context
    (support_resistance_rejection: H1, adaptive_multi_timeframe_
    breakout: H4, gold_1/gold_2_zero_reversal: H4) go through the
    same bounded-tail, no-lookahead MTF adapter pattern already
    proven in backtest_gold_1.py/backtest_smc_hazam.py, generalized
    here to take an arbitrary context timeframe instead of being
    hardcoded to H4.

Known simplification: rsi_bollinger_mean_reversion and support_
resistance_rejection are scheduled with trigger_kind="zone_confirmation",
which in live trading gets an extra "is the zone still this close to
the live quote" re-check (validate_live_zone_entry in
ai_strategy_schedule.py) on top of generate_signal[_with_context].
That re-check isn't replicated here, so their true live count would be
slightly lower than what this script reports - flagged, not hidden.

gold_2_zero_reversal is included because its retirement PR had not
been merged as of this script being written - if merged since, drop
that row's contribution from the total to get the current picture.

Usage: python scripts/backtest_monthly_all_strategies.py
       python scripts/backtest_monthly_all_strategies.py --source dukascopy \\
           --start 2019-03-01 --end 2019-04-01    # any past month, Dukascopy candles
In Dukascopy mode only history_source.VERIFIED_SYMBOLS are run (the others
are reported as "not verified"), and the summary CSV goes to
backend/data/validation/reference_monthly_all_strategies/.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import MetaTrader5 as mt5
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from ai_trading_engine.backtest.engine import BacktestConfig, BacktestEngine
from ai_trading_engine.backtest.metrics import compute_performance
from ai_trading_engine.strategies.base import Strategy
from ai_trading_engine.strategies.adaptive_multi_timeframe_breakout import AdaptiveMultiTimeframeBreakout
from ai_trading_engine.strategies.breakout import VolatilitySqueezeBreakout
from ai_trading_engine.strategies.fx_scalper import FxEmaRsiAtrScalper
from ai_trading_engine.strategies.gold_supply_demand import Gold1SupplyDemand, Gold2ZeroReversal
from ai_trading_engine.strategies.mean_reversion import RsiBollingerMeanReversion
from ai_trading_engine.strategies.momentum import MacdMomentum
from ai_trading_engine.strategies.support_resistance import SupportResistanceRejection
from ai_trading_engine.strategies.trend_following import EmaTrendFollowing
from history_source import VERIFIED_SYMBOLS, get_frames, output_dir, parse_source_args

MAJORS = ("GBPUSD", "EURUSD", "USDJPY", "AUDUSD", "USDCAD", "USDCHF", "NZDUSD")
ALL_SYMBOLS = MAJORS + ("XAUUSD",)
FX_SCALPER_SYMBOLS = ("EURUSD", "GBPUSD", "USDJPY", "AUDUSD")

TF_MINUTES = {"M1": 1, "M5": 5, "M15": 15, "H1": 60, "H4": 240}
MT5_TF = {
    "M1": mt5.TIMEFRAME_M1, "M5": mt5.TIMEFRAME_M5, "M15": mt5.TIMEFRAME_M15,
    "H1": mt5.TIMEFRAME_H1, "H4": mt5.TIMEFRAME_H4,
}
# ~1 calendar month of primary-timeframe candles, generously padded for weekends/gaps.
PRIMARY_COUNT = {"M1": 35_000, "M5": 8_500, "M15": 3_200, "H1": 800}
CONTEXT_COUNT = {"H1": 900, "H4": 300}
CONTEXT_MIN_BARS = {"H1": 60, "H4": 60}
PRIMARY_TAIL_WINDOW = {"M1": 220, "M5": 220, "M15": 220, "H1": 220}

PIP_SIZE = {"XAUUSD": 0.10, "USDJPY": 0.01}
DEFAULT_PIP_SIZE = 0.0001

# Set by main() from --source/--start/--end; MT5 unless asked otherwise.
SOURCE = "mt5"
START: pd.Timestamp | None = None
END: pd.Timestamp | None = None
# Dukascopy warm-up before --start: well past every strategy's
# min_bars_required (<= 260) and the bounded MTF tail window (220).
DUKASCOPY_PRIMARY_WARMUP = 500


def rates_to_frame(rates) -> pd.DataFrame:
    frame = pd.DataFrame(rates)
    frame["timestamp"] = pd.to_datetime(frame["time"], unit="s", utc=True)
    return frame.set_index("timestamp").sort_index()


class GenericMTFBacktest(Strategy):
    """Bounded-tail, no-lookahead MTF adapter - same pattern as
    Gold1MTFBacktest/SMCHazamMTFBacktest, generalized to any single
    context timeframe instead of being hardcoded to H4."""

    def __init__(self, base: Strategy, context_tf: str, context_df: pd.DataFrame, primary_tf: str):
        self.base = base
        self.name = base.name
        self.suitable_regimes = base.suitable_regimes
        self.min_bars_required = base.min_bars_required
        self.context_tf = context_tf
        self.context_df = context_df.sort_index()
        self.context_close_times = self.context_df.index + pd.Timedelta(minutes=TF_MINUTES[context_tf])
        self.tail_window = PRIMARY_TAIL_WINDOW[primary_tf]

    def generate_signal(self, df: pd.DataFrame, symbol: str):
        if not self.validate_data(df):
            return None
        now = pd.Timestamp(df.index[-1])
        end = self.context_close_times.searchsorted(now, side="right")
        context = self.context_df.iloc[:end]
        if len(context) < CONTEXT_MIN_BARS[self.context_tf]:
            return None
        window = df.tail(self.tail_window)
        return self.base.generate_signal_with_context(
            window, symbol, context_candles={self.context_tf: context}
        )


# (strategy_class, primary_tf, context_tf_or_None, symbol_list)
STRATEGY_PLAN = [
    (EmaTrendFollowing, "H1", None, ALL_SYMBOLS),
    (MacdMomentum, "M15", None, ALL_SYMBOLS),
    (RsiBollingerMeanReversion, "M5", None, ALL_SYMBOLS),
    (VolatilitySqueezeBreakout, "M15", None, ALL_SYMBOLS),
    (SupportResistanceRejection, "M5", "H1", ALL_SYMBOLS),
    (AdaptiveMultiTimeframeBreakout, "H1", "H4", ALL_SYMBOLS),
    (FxEmaRsiAtrScalper, "M5", None, FX_SCALPER_SYMBOLS),
    (Gold1SupplyDemand, "M1", "H4", ("XAUUSD",)),
    (Gold2ZeroReversal, "M1", "H4", ("XAUUSD",)),
]


def fetch(symbol: str, tf: str, count: int) -> pd.DataFrame:
    rates = mt5.copy_rates_from_pos(symbol, MT5_TF[tf], 0, count)
    return rates_to_frame(rates) if rates is not None and len(rates) else pd.DataFrame()


def load(symbol: str, primary_tf: str, context_tf: str | None):
    if SOURCE == "dukascopy":
        warmup = {primary_tf: DUKASCOPY_PRIMARY_WARMUP}
        if context_tf:
            warmup[context_tf] = CONTEXT_COUNT[context_tf]
        timeframes = [primary_tf] + ([context_tf] if context_tf else [])
        frames = get_frames(symbol, timeframes, START, END, warmup_bars=warmup)
        return frames[primary_tf], frames.get(context_tf) if context_tf else None
    if not mt5.initialize():
        raise RuntimeError(f"MT5 initialize failed: {mt5.last_error()}")
    try:
        mt5.symbol_select(symbol, True)
        primary = fetch(symbol, primary_tf, PRIMARY_COUNT[primary_tf])
        context = fetch(symbol, context_tf, CONTEXT_COUNT[context_tf]) if context_tf else None
    finally:
        mt5.shutdown()
    return primary, context


def run_one(strategy_cls, primary_tf: str, context_tf: str | None, symbol: str) -> dict:
    if SOURCE == "dukascopy" and symbol not in VERIFIED_SYMBOLS:
        return {
            "strategy": strategy_cls.name, "symbol": symbol, "trades": 0, "note": "not verified",
        }
    primary, context = load(symbol, primary_tf, context_tf)

    if primary.empty or (context_tf and (context is None or context.empty)):
        return {"strategy": strategy_cls.name, "symbol": symbol, "trades": 0, "note": "no data"}

    base = strategy_cls()
    strategy = GenericMTFBacktest(base, context_tf, context, primary_tf) if context_tf else base

    pip_size = PIP_SIZE.get(symbol, DEFAULT_PIP_SIZE)
    config = BacktestConfig(
        initial_balance=3_000.0, spread_pips=2.0, slippage_pips=0.5,
        pip_size=pip_size, pip_value_per_lot=10.0, risk_per_trade_pct=0.25,
        lot_step=0.01, volume_min=0.01, volume_max=100.0,
        allow_multiple_open=False, close_open_trade_at_end=True,
    )
    engine = BacktestEngine(config)
    # Dukascopy frames carry warm-up bars before --start; trade only from it.
    result = engine.run(
        primary, strategy, symbol, trade_start_time=START if SOURCE == "dukascopy" else None
    )
    trades = result["trades"]
    report = compute_performance(trades, result["equity_curve"]) if len(trades) else None

    return {
        "strategy": strategy_cls.name, "symbol": symbol, "trades": len(trades),
        "win_rate": round(report.win_rate * 100, 1) if report else None,
        "pf": report.profit_factor if report else None,
        "net_pnl": round(float(trades["pnl"].sum()), 2) if len(trades) else 0.0,
        "primary_bars": len(primary), "window": f"{primary.index[0]} -> {primary.index[-1]}",
    }


def main():
    global SOURCE, START, END
    SOURCE, START, END = parse_source_args(sys.argv[1:])
    started = time.perf_counter()
    rows = []
    for strategy_cls, primary_tf, context_tf, symbols in STRATEGY_PLAN:
        for symbol in symbols:
            t0 = time.perf_counter()
            row = run_one(strategy_cls, primary_tf, context_tf, symbol)
            row["elapsed_s"] = round(time.perf_counter() - t0, 1)
            rows.append(row)
            print(f"{row['strategy']:32s} {symbol:8s} trades={row['trades']:4d}  "
                  f"({row['elapsed_s']:.1f}s)", flush=True)

    df = pd.DataFrame(rows)
    out_path = Path(__file__).resolve().parent / "monthly_all_strategies_summary.csv"
    if SOURCE == "dukascopy":
        out_path = output_dir("reference_monthly_all_strategies") / (
            f"monthly_all_strategies_summary_dukascopy_{START:%Y%m%d}_{END:%Y%m%d}.csv"
        )
    df.to_csv(out_path, index=False)

    print(f"\n=== TOTAL elapsed: {time.perf_counter() - started:.1f}s ===")
    print(f"\n--- Grand total trades across the whole approved roster, ~1 month ---")
    print(f"Total trades: {df['trades'].sum()}")
    print(f"\nPer strategy:")
    print(df.groupby("strategy")["trades"].sum().sort_values(ascending=False).to_string())
    print(f"\nFull breakdown written to {out_path}")


if __name__ == "__main__":
    main()
