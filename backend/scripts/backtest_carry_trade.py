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
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import MetaTrader5 as mt5
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ai_trading_engine.backtest.engine import BacktestConfig, BacktestEngine
from ai_trading_engine.backtest.metrics import compute_performance
from ai_trading_engine.strategies.carry_trade import CarryTrade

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


def run_one(symbol: str, strategy_kwargs: dict | None = None, suffix: str = "") -> None:
    strategy_kwargs = strategy_kwargs or {}
    if not mt5.initialize():
        raise RuntimeError(f"MT5 initialize failed: {mt5.last_error()}")
    try:
        mt5.symbol_select(symbol, True)
        h1 = rates_to_frame(mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_H1, 0, H1_COUNT))
        info = mt5.symbol_info(symbol)
    finally:
        mt5.shutdown()

    if h1 is None or len(h1) == 0 or info is None:
        print(f"\n=== {symbol}: NO DATA ===")
        return

    swap_pips_long = info.swap_long / 10.0
    swap_pips_short = info.swap_short / 10.0
    print(f"\n{symbol} H1 - {len(h1):,} candles ({h1.index[0]} -> {h1.index[-1]})")
    print(f"{symbol} live swap: long={info.swap_long:.2f} points ({swap_pips_long:.2f} pips/day), "
          f"short={info.swap_short:.2f} points ({swap_pips_short:.2f} pips/day)")

    pip_size = pip_size_for(symbol)
    config = BacktestConfig(
        initial_balance=3_000.0,
        spread_pips=2.0,
        slippage_pips=0.5,
        pip_size=pip_size,
        pip_value_per_lot=10.0,
        risk_per_trade_pct=0.25,
        lot_step=0.01,
        volume_min=0.01,
        volume_max=100.0,
        allow_multiple_open=False,
        close_open_trade_at_end=True,
        swap_pips_long=swap_pips_long,
        swap_pips_short=swap_pips_short,
    )

    # CarryTrade's own min_carry_points threshold and default snapshot
    # are calibrated in raw MT5 "points" (matching its module docstring's
    # "AUDUSD +6.3, NZDUSD +2.8 points/day") - only BacktestConfig's
    # swap_pips_long/short (the $ accrual math) needs the /10 pip
    # conversion. Passing the divided value here too was a real bug
    # (caught 2026-08-29): 0.63 < the default min_carry_points=2.0
    # threshold, so the strategy silently never considered AUDUSD
    # carry-favorable at all - 0 trades wasn't "no setups found", it
    # was this unit mismatch.
    strategy = CarryTrade(
        swap_long={symbol: info.swap_long},
        swap_short={symbol: info.swap_short},
        **strategy_kwargs,
    )
    engine = BacktestEngine(config)

    started = time.perf_counter()
    result = engine.run(h1, strategy, symbol)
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
        trades.to_csv(out_path)
        print(f"Trades written to {out_path}")


def main():
    symbols = DEFAULT_SYMBOLS
    for arg in sys.argv[1:]:
        if arg.startswith("--symbol="):
            symbols = [arg.split("=", 1)[1]]
        if arg.startswith("--bars="):
            global H1_COUNT
            H1_COUNT = int(arg.split("=", 1)[1])

    strategy_kwargs = {}
    suffix = ""
    if "--wider-stop" in sys.argv:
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

    for arg in sys.argv:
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

    for symbol in symbols:
        run_one(symbol, strategy_kwargs, suffix=suffix)


if __name__ == "__main__":
    main()
