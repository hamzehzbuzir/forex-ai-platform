"""Backtest carry_trade against real H1 history, using the shared
BacktestEngine/compute_performance pipeline WITH swap accrual enabled
(BacktestConfig.swap_pips_long/short) - the first backtest script in
this repo that actually models overnight rollover cost/credit, since
that's this strategy's entire second source of edge beyond the price
move itself. Read-only MT5 history only - no order_check/order_send.

Swap conversion: MT5 reports swap in "points" (symbol_info().swap_
long/swap_short), but this engine's pip_size convention is 10x a raw
MT5 point for every symbol already used in this codebase (verified:
XAUUSD pip_size=0.10 vs MT5 point=0.01, USDJPY pip_size=0.01 vs point=
0.001, majors pip_size=0.0001 vs point=0.00001 - all a clean 10x).
So swap_pips = mt5_swap_points / 10, computed fresh from live MT5 data
at run time rather than relying on carry_trade.py's baked-in default
snapshot, since this script can just ask the broker directly.

Usage:
  python scripts/backtest_carry_trade.py                 # AUDUSD + NZDUSD
  python scripts/backtest_carry_trade.py --symbol=AUDUSD  # one symbol only

Dukascopy history instead of MT5 (same strategy, config and engine; only
the candles change; swaps still come from MT5 symbol_info unless pinned
with --swap-long=/--swap-short= in raw MT5 points; trades CSV goes to
backend/data/validation/reference_carry_trade/):
  python scripts/backtest_carry_trade.py --symbol=AUDJPY --stop-atr-mult=4.5 \\
      --source dukascopy --start 2016-01-01 --end 2026-11-06 --swap-long=5.6 --swap-short=-12.8
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import MetaTrader5 as mt5
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from history_source import get_frames, output_dir, parse_source_args

from ai_trading_engine.backtest.engine import BacktestConfig, BacktestEngine
from ai_trading_engine.backtest.metrics import compute_performance
from ai_trading_engine.strategies.carry_trade import CarryTrade

# Set by main() from --source/--start/--end; MT5 unless asked otherwise.
SOURCE = "mt5"
START: pd.Timestamp | None = None
END: pd.Timestamp | None = None
SWAP_OVERRIDE: dict[str, float] = {}
# EMA100 on H1 needs a few thousand bars to forget its first value.
DUKASCOPY_WARMUP_BARS = 5_000

DEFAULT_SYMBOLS = ["AUDUSD", "NZDUSD"]
H1_COUNT = 10_000  # ~14 months of H1 candles; override with --bars=

# Why history depth matters here specifically, and where it stops being
# honest (measured 2026-09-06): carry trades are HELD, ~5-7 days each,
# and the backtest runs one position at a time - so trade count is
# bounded by holding period, not by how often the entry triggers.
# EURAUD produced only 21-23 trades over 14 months no matter how the
# entry condition was loosened, which is simply the arithmetic of a
# 6-day average hold. More history is the only real way to reach the
# 30-trade minimum.
#
# The hard limit on that: this script applies TODAY's swap rate to every
# historical bar. MT5 offers H1 data back to 2010, but running that far
# would credit today's +9.6 points/day EURAUD carry across the
# zero-interest years when that differential did not exist - inventing
# an edge rather than measuring one. ~30k bars reaches late 2021, which
# keeps the sample inside the rate-hiking era where these differentials
# are real. Do not extend much past that without modelling historical
# swap rates properly.

PIP_SIZE = {"XAUUSD": 0.10}
DEFAULT_PIP_SIZE = 0.0001
JPY_PIP_SIZE = 0.01


def pip_size_for(symbol: str) -> float:
    """Any JPY-quoted pair is 0.01, not just USDJPY.

    Added 2026-09-06 when this script was pointed at cross pairs for the
    first time: the old dict listed USDJPY explicitly, so AUDJPY (and
    every other JPY cross) would silently have fallen back to 0.0001 and
    reported pip figures 100x too large.
    """
    if symbol.upper().endswith("JPY"):
        return JPY_PIP_SIZE
    return PIP_SIZE.get(symbol, DEFAULT_PIP_SIZE)


def rates_to_frame(rates) -> pd.DataFrame:
    frame = pd.DataFrame(rates)
    frame["timestamp"] = pd.to_datetime(frame["time"], unit="s", utc=True)
    return frame.set_index("timestamp").sort_index()


def make_config(
    symbol: str,
    swap_long_points: float,
    swap_short_points: float,
    *,
    spread_pips: float = 2.0,
    slippage_pips: float = 0.5,
) -> BacktestConfig:
    """The engine config every carry_trade backtest here runs with.

    Swaps arrive in raw MT5 points; the engine accrues pips (see module
    docstring), hence the /10. Costs are parameters only so the Dukascopy
    validation harness can pass its own cost model - defaults are the
    values this script has always used.
    """
    return BacktestConfig(
        initial_balance=3_000.0,
        spread_pips=spread_pips,
        slippage_pips=slippage_pips,
        pip_size=pip_size_for(symbol),
        pip_value_per_lot=10.0,
        risk_per_trade_pct=0.25,
        lot_step=0.01,
        volume_min=0.01,
        volume_max=100.0,
        allow_multiple_open=False,
        close_open_trade_at_end=True,
        swap_pips_long=swap_long_points / 10.0,
        swap_pips_short=swap_short_points / 10.0,
    )


def make_strategy(
    symbol: str, swap_long_points: float, swap_short_points: float, strategy_kwargs: dict
) -> CarryTrade:
    # CarryTrade's own min_carry_points threshold and default snapshot
    # are calibrated in raw MT5 "points" (matching its module docstring's
    # "AUDUSD +6.3, NZDUSD +2.8 points/day") - only BacktestConfig's
    # swap_pips_long/short (the $ accrual math) needs the /10 pip
    # conversion. Passing the divided value here too was a real bug
    # (caught 2026-08-29): 0.63 < the default min_carry_points=2.0
    # threshold, so the strategy silently never considered AUDUSD
    # carry-favorable at all - 0 trades wasn't "no setups found", it
    # was this unit mismatch.
    return CarryTrade(
        swap_long={symbol: swap_long_points},
        swap_short={symbol: swap_short_points},
        **strategy_kwargs,
    )


def _load_h1_and_swaps(symbol: str):
    """(h1 frame, swap_long_points, swap_short_points) from the chosen source."""
    if SOURCE == "dukascopy":
        h1 = get_frames(symbol, ["H1"], START, END, warmup_bars={"H1": DUKASCOPY_WARMUP_BARS})["H1"]
        if "long" in SWAP_OVERRIDE and "short" in SWAP_OVERRIDE:
            return h1, SWAP_OVERRIDE["long"], SWAP_OVERRIDE["short"]
        if not mt5.initialize():
            raise RuntimeError(
                f"MT5 initialize failed ({mt5.last_error()}); pass --swap-long= and --swap-short="
            )
        try:
            info = mt5.symbol_info(symbol)  # read-only: today's swap rates
        finally:
            mt5.shutdown()
        if info is None:
            return h1, None, None
        return (
            h1,
            SWAP_OVERRIDE.get("long", info.swap_long),
            SWAP_OVERRIDE.get("short", info.swap_short),
        )

    if not mt5.initialize():
        raise RuntimeError(f"MT5 initialize failed: {mt5.last_error()}")
    try:
        mt5.symbol_select(symbol, True)
        h1 = rates_to_frame(mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_H1, 0, H1_COUNT))
        info = mt5.symbol_info(symbol)
    finally:
        mt5.shutdown()
    if info is None:
        return h1, None, None
    return h1, info.swap_long, info.swap_short


def run_one(symbol: str, strategy_kwargs: dict | None = None, suffix: str = "") -> None:
    strategy_kwargs = strategy_kwargs or {}
    h1, swap_long_points, swap_short_points = _load_h1_and_swaps(symbol)

    if h1 is None or len(h1) == 0 or swap_long_points is None:
        print(f"\n=== {symbol}: NO DATA ===")
        return

    config = make_config(symbol, swap_long_points, swap_short_points)
    print(f"\n{symbol} H1 - {len(h1):,} candles ({h1.index[0]} -> {h1.index[-1]}) [{SOURCE}]")
    print(f"{symbol} live swap: long={swap_long_points:.2f} points "
          f"({config.swap_pips_long:.2f} pips/day), "
          f"short={swap_short_points:.2f} points ({config.swap_pips_short:.2f} pips/day)")

    strategy = make_strategy(symbol, swap_long_points, swap_short_points, strategy_kwargs)
    engine = BacktestEngine(config)

    started = time.perf_counter()
    # Dukascopy frames carry warm-up bars before --start; trade only from it.
    trade_start = START if SOURCE == "dukascopy" else None
    result = engine.run(h1, strategy, symbol, trade_start_time=trade_start)
    elapsed = time.perf_counter() - started

    trades = result["trades"]
    report = compute_performance(trades, result["equity_curve"])
    exit_counts = trades["exit_reason"].value_counts().to_dict() if len(trades) else {}

    print(f"Elapsed: {elapsed:.1f}s")
    print(f"--- carry_trade on {symbol} ---")
    print(f"Trades       : {report.n_trades}")
    print(f"Win Rate     : {report.win_rate * 100:.2f}%")
    print(f"Profit Factor: {report.profit_factor}")
    print(f"Expectancy   : ${report.expectancy:.2f}")
    print(f"Max Drawdown : {report.max_drawdown_pct:.2f}%")
    print(f"Total Return : {report.total_return_pct:.2f}%")
    print(f"Sharpe       : {report.sharpe_ratio}")
    print(f"Consistency  : {report.consistency_score}")
    print(f"Exit reasons : {exit_counts}")
    print(f"Passes gate  : {report.passes_thresholds()}")

    if len(trades):
        total_swap = trades["swap_accrued"].sum() if "swap_accrued" in trades.columns else float("nan")
        print(f"Total swap accrued across all trades: ${total_swap:.2f}")
        out_path = Path(__file__).resolve().parent / f"carry_trade_backtest_trades_{symbol}{suffix}.csv"
        if SOURCE == "dukascopy":
            out_path = output_dir("reference_carry_trade") / (
                f"carry_trade_backtest_trades_{symbol}{suffix}_dukascopy_"
                f"{START:%Y%m%d}_{END:%Y%m%d}.csv"
            )
        trades.to_csv(out_path)
        print(f"Trades written to {out_path}")


def strategy_options(argv: list[str]) -> tuple[dict, str]:
    """(CarryTrade kwargs, output-file suffix) for the strategy flags in argv."""
    strategy_kwargs = {}
    suffix = ""
    if "--wider-stop" in argv:
        # Diagnosed 2026-08-30 from real AUDUSD trade data (159 trades):
        # win rate (32.7%) is only 0.6 points under the 33.3% breakeven
        # for the configured 2:1 R:R, and avg win/loss ($14.17/-$7.08)
        # already matches that ratio exactly - exits aren't miscalibrated,
        # entries are just barely short of breakeven. Widening the stop
        # (keeping the 2:1 ratio fixed, so target widens proportionally)
        # tests whether trades are getting stopped out by ordinary
        # pullback noise just before reversing back in favor.
        strategy_kwargs["stop_atr_mult"] = 3.5
        suffix = "_wider_stop"

    for arg in argv:
        # Explicit override to test intermediate/further values along
        # the same real, working axis --wider-stop found (2.5 -> 3.5
        # took PF 0.972 -> 1.134, Sharpe/consistency both cleared the
        # gate - only PF is still short).
        if arg.startswith("--stop-atr-mult="):
            strategy_kwargs["stop_atr_mult"] = float(arg.split("=", 1)[1])
            suffix = f"_stop{arg.split('=', 1)[1]}".replace(".", "")
        # Widens how far back the pullback touch may sit. Motivated by
        # the identical single-bar brittleness found in volatility_
        # squeeze_breakout, whose fix took it from 0 live trades to 799
        # backtested ones. Target here is EURAUD, which scored the best
        # profit factor of every carry symbol tested (2.036) but produced
        # only 23 trades - seven short of the 30-trade minimum.
        if arg.startswith("--pullback-bars="):
            strategy_kwargs["pullback_recency_bars"] = int(arg.split("=", 1)[1])
            suffix += f"_pb{arg.split('=', 1)[1]}"
    return strategy_kwargs, suffix


def main():
    global SOURCE, START, END, H1_COUNT
    symbols = DEFAULT_SYMBOLS
    for arg in sys.argv[1:]:
        if arg.startswith("--symbol="):
            symbols = [arg.split("=", 1)[1]]
        if arg.startswith("--bars="):
            H1_COUNT = int(arg.split("=", 1)[1])
        if arg.startswith("--swap-long="):
            SWAP_OVERRIDE["long"] = float(arg.split("=", 1)[1])
        if arg.startswith("--swap-short="):
            SWAP_OVERRIDE["short"] = float(arg.split("=", 1)[1])
    SOURCE, START, END = parse_source_args(sys.argv[1:])

    strategy_kwargs, suffix = strategy_options(sys.argv)
    for symbol in symbols:
        run_one(symbol, strategy_kwargs, suffix=suffix)


if __name__ == "__main__":
    main()
