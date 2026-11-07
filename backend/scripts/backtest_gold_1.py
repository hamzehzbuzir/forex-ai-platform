"""Backtest gold_1 (Gold1SupplyDemand) against real XAUUSD M1 history with
H4 structure context, using the shared BacktestEngine/compute_performance
pipeline. Read-only MT5 history only - no order_check/order_send.

gold_1 needs H4 structure alongside M1 entries, which BacktestEngine's
single-timeframe generate_signal() doesn't support directly. Adapter
pattern follows scripts/backtest_strategy6_10000.py's
Strategy6MTFBacktest: hold the full H4 series, no-lookahead-slice it to
what would actually be closed at the current M1 bar's close time, and
call generate_signal_with_context().

Performance note: BacktestEngine.run() passes a *growing* window
(df.iloc[:i+1]) into generate_signal() every step, and clears the
indicator cache every step (see engine.py's clear_indicator_cache()
call) - so any indicator computed on the full window is recomputed
from scratch every bar, which is O(n) per step / O(n^2) total. That's
fine at H1/H4 scale (~10k candles) but not at raw M1 scale (100k+
candles). gold_1's own logic only ever reads atr(df, 14).iloc[-1] and
df.iloc[-1] from the primary-timeframe frame (verified by reading
gold_supply_demand.py) - full M1 history back to bar 0 is never
needed. So this adapter trims the M1 window to a bounded tail before
calling the real strategy, which is behaviourally identical for
gold_1 and turns the M1 side back into O(1) per step.

Dukascopy history instead of MT5 (same flags, adapter and engine; only the
candles change; trades CSV goes to backend/data/validation/reference_gold_1/):
  python scripts/backtest_gold_1.py --source dukascopy --start 2021-01-01 --end 2022-01-01
  python scripts/backtest_gold_1.py --zero-reversal --source dukascopy --start 2021-01-01 --end 2022-01-01
This reference path is slow on M1 (~4-5 ms per bar: the full-window
validate_data and the per-bar H4 structure recompute); for multi-year runs
use scripts/validate_on_dukascopy.py, whose adapter is proven decision-for-
decision identical to this one and runs year chunks in parallel.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path
from types import SimpleNamespace

import MetaTrader5 as mt5
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from history_source import get_frames, output_dir, parse_source_args

from ai_trading_engine.backtest.engine import BacktestConfig, BacktestEngine
from ai_trading_engine.backtest.metrics import compute_performance
from ai_trading_engine.strategies.base import Strategy
from ai_trading_engine.strategies.gold_supply_demand import Gold1SupplyDemand, Gold2ZeroReversal

SYMBOL = "XAUUSD"
M1_COUNT = 400_000  # ~14 months - matches the already-validated short-only sample; override with --bars=

# Why re-running on more than 14 months matters (2026-09-07): carry_trade
# was validated on ~14 months across four symbols, scoring PF 1.32-2.04.
# Re-run on ~4 years, three of those four fell to PF 0.99 - including the
# symbol that was live at the time. gold_1's own approval rests on a
# 55-trade sample, which is smaller still, so it deserves the same check.
# MT5 holds ~1.2M XAUUSD M1 bars (back to 2023-04).
H4_COUNT = 3_000
M1_TAIL_WINDOW = 220  # >> min_bars_required(60) and atr_period(14), see module docstring
MIN_H4_CONTEXT_BARS = 70


def rates_to_frame(rates) -> pd.DataFrame:
    frame = pd.DataFrame(rates)
    frame["timestamp"] = pd.to_datetime(frame["time"], unit="s", utc=True)
    return frame.set_index("timestamp").sort_index()


class Gold1MTFBacktest(Strategy):
    """BacktestEngine-compatible adapter: bounded M1 tail + no-lookahead H4 slice."""

    def __init__(self, h4: pd.DataFrame, strategy_cls=Gold1SupplyDemand, **strategy_kwargs):
        self.base = strategy_cls(**strategy_kwargs)
        self.name = self.base.name
        self.suitable_regimes = self.base.suitable_regimes
        self.min_bars_required = self.base.min_bars_required
        self.h4 = h4.sort_index()
        # MT5 timestamp = bar OPEN time, so an H4 bar opened at 08:00 is
        # only usable as closed context after 12:00.
        self.h4_close_times = self.h4.index + pd.Timedelta(hours=4)

    def generate_signal(self, df: pd.DataFrame, symbol: str):
        if not self.validate_data(df):
            return None

        m1_close_time = pd.Timestamp(df.index[-1])
        context_end = self.h4_close_times.searchsorted(m1_close_time, side="right")
        h4_context = self.h4.iloc[:context_end]
        if len(h4_context) < MIN_H4_CONTEXT_BARS:
            return None

        window = df.tail(M1_TAIL_WINDOW)
        return self.base.generate_signal_with_context(
            window, symbol, context_candles={"H4": h4_context}
        )


def _apply_bar_override() -> None:
    global M1_COUNT
    for arg in sys.argv[1:]:
        if arg.startswith("--bars="):
            M1_COUNT = int(arg.split("=", 1)[1])


def strategy_options(argv) -> tuple[type, dict, dict]:
    """(strategy class, strategy kwargs, BacktestConfig kwargs) for the flags in argv.

    Exactly the flag handling main() has always done, factored out so the
    Dukascopy validation harness (scripts/validate_on_dukascopy.py) gets the
    identical strategy and engine configuration from the same flags instead
    of a copy of them. `_sys` stands in for the sys module the flag checks
    below were written against.
    """
    _sys = SimpleNamespace(argv=list(argv))
    strategy_kwargs = {}
    strategy_cls = Gold1SupplyDemand
    if "--zero-reversal" in _sys.argv:
        strategy_cls = Gold2ZeroReversal
        # Class default (require_directional_close=True, reward_risk=1.0
        # static TP) unless --hit-and-run is also passed, in which case
        # the ceiling widens to 2.0 since early-exit does the real work -
        # see the config_kwargs block below. One variable changed at a
        # time: this isolates the confirmation-tier change from the
        # exit-style change instead of testing both at once.
        strategy_kwargs = {"reward_risk": 2.0} if "--hit-and-run" in _sys.argv else {}
        if "--short-only" in _sys.argv:
            strategy_kwargs.update(allow_long=False, allow_short=True)
        elif "--long-only" in _sys.argv:
            strategy_kwargs.update(allow_long=True, allow_short=False)
        if "--skip-first-touch" in _sys.argv:
            # Diagnosed 2026-08-24 from the short-only light-confirm trade
            # data: first touch of a zone loses (7 trades, 14.3% WR,
            # -$37.71) while repeat touches win (68 trades, 58.8% WR,
            # +$52.34, PF~1.22 estimated) - same asymmetry gold_1 itself
            # was tuned around.
            strategy_kwargs["short_zone_touch_minimum"] = 2
        if "--wider-target" in _sys.argv:
            # Diagnosed 2026-08-24 from the skip-first-touch short-only
            # result (72 trades, PF 1.123 - just under the 1.2 gate):
            # avg win $7.36 < avg loss $8.64 despite a 56.94% win rate,
            # i.e. the flat 1:1 target is a bit tight against the stop.
            # Widening to 1.3:1 (same stop, further target) is the next
            # single-variable test, not a guess pulled from nowhere.
            strategy_kwargs["reward_risk"] = 1.3
        if "--tighter-stop" in _sys.argv:
            # Diagnosed 2026-08-24: widening the target alone hit
            # diminishing returns (PF 1.05 -> 1.12 -> 1.16 for +0.07 then
            # +0.04 as reward_risk went 1.0 -> flat -> 1.3), because a
            # wider target also lowers win rate. Attacking the other side
            # of the same avg-win-vs-avg-loss gap instead: the stop sits
            # stop_buffer_atr_mult(0.2)*ATR past the zone edge by default;
            # halving that tightens every loss without touching the
            # target or the entry criteria at all.
            strategy_kwargs["stop_buffer_atr_mult"] = 0.1
    elif "--short-only" in _sys.argv:
        strategy_kwargs = {"allow_long": False, "allow_short": True}
    elif "--long-only" in _sys.argv:
        strategy_kwargs = {"allow_long": True, "allow_short": False}
    elif "--long-only-first-touch" in _sys.argv:
        strategy_kwargs = {"allow_long": True, "allow_short": False, "long_zone_touch_limit": 1}

    if "--strict-impulse" in _sys.argv:
        # Diagnosed 2026-08-25 from the plain long-only result (17
        # trades/14mo, 35.29% WR, PF 1.067 - barely above breakeven,
        # already first-touch-restricted by class default): win rate,
        # not R:R, is the actual problem here (avg win $15.59 > avg
        # loss $7.97 despite the low win rate) - entries are the weak
        # link, not exits. Hypothesis: demand zones formed by only a
        # borderline-impulsive H4 candle (default impulse_atr_mult=1.5x
        # ATR) are lower quality for longs specifically; raising the bar
        # to 2.5x keeps only the strongest H4 breakouts as valid zones.
        strategy_kwargs["impulse_atr_mult"] = 2.5

    if "--long-unrestricted-touch" in _sys.argv:
        # Diagnosed 2026-08-26 at the account owner's suggestion: the
        # live long_zone_touch_limit=1 (first-touch-only) default traces
        # back to an OLDER mixed long+short backtest (demand-zone longs
        # decaying with reuse: first touch +$5.88/17, repeats
        # -$54.37/65 - see gold_supply_demand.py's _bump_zone_touch
        # docstring). That was diagnosed before the current
        # require_reaction_candle/liquidity-sweep defaults were
        # finalized, and the plain long-only test under today's config
        # (17 trades, 35.29% WR, PF 1.067) is already first-touch-
        # capped and still weak - worth directly re-checking whether
        # that cap still holds today, mirroring short's own config
        # (short_zone_touch_minimum=1, i.e. no cap at all) onto long,
        # rather than assuming the old diagnosis still applies.
        strategy_kwargs["long_zone_touch_limit"] = 9999

    if "--deeper-entry" in _sys.argv:
        # Diagnosed 2026-08-26 from re-reading the original gold-scalp
        # course transcripts at the account owner's request: the
        # instructor states (video_07 of the original 9-video set,
        # ~t684-716s, sell example) that he prefers entering from the
        # zone's far edge rather than the near edge, for a better risk
        # ratio and to avoid a "fear phase" of premature stop-outs -
        # confirmed by the account owner to apply the same way to buys.
        # Mechanically, gold_1's proximal_fraction=0.5 default ALREADY
        # implements this far-edge concept symmetrically for both
        # directions (same formula, mirrored zone_low/zone_high roles -
        # verified by tracing the actual boolean logic, not assumed),
        # so this isn't a missing rule. What hasn't been tested: going
        # further than the existing 50%-depth requirement. Raising
        # proximal_fraction to 0.75 requires price to reach all the way
        # to within 25% of the zone's true far edge before a long
        # entry counts, instead of just the midpoint - a tighter,
        # closer-to-the-boundary entry, same principle pushed harder.
        strategy_kwargs["proximal_fraction"] = 0.75

    for arg in _sys.argv:
        # Explicit override, e.g. --proximal-fraction=0.65, to test
        # intermediate values along the same real, working axis
        # --deeper-entry found (0.5 -> 1.226 PF at 0.75) without
        # needing a new named flag per value tried.
        if arg.startswith("--proximal-fraction="):
            strategy_kwargs["proximal_fraction"] = float(arg.split("=", 1)[1])

    if "--mtf-align" in _sys.argv:
        # 2026-08-26: opt-in multi-timeframe confirmation (see
        # Gold1SupplyDemand._mtf_aligned's own docstring) - tested here
        # combined with the deeper-entry finding (0.65, the plateau
        # value: 0.55-0.75 all gave the identical 18 trades/PF 1.226)
        # since both real levers found so far are complementary, not
        # competing (one narrows entry precision, one adds a
        # cross-timeframe confirmation gate).
        strategy_kwargs["require_mtf_alignment"] = True
        strategy_kwargs.setdefault("proximal_fraction", 0.65)

    config_kwargs = dict(
        initial_balance=3_000.0,
        spread_pips=2.0,
        slippage_pips=0.5,
        pip_size=0.10,
        pip_value_per_lot=10.0,
        risk_per_trade_pct=0.25,
        lot_step=0.01,
        volume_min=0.01,
        volume_max=100.0,
        allow_multiple_open=False,
        close_open_trade_at_end=True,
    )
    if strategy_cls is Gold2ZeroReversal and "--hit-and-run" in _sys.argv:
        # "Hit and run" scalp exit per the account owner's re-read of the
        # course transcripts (2026-08-24): grab 1R the instant it's
        # touched rather than waiting for the static (2R) take_profit,
        # and never let a stalling position ride past 2 M1 bars.
        config_kwargs["early_exit_r_multiple"] = 1.0
        config_kwargs["max_hold_bars"] = 2
    return strategy_cls, strategy_kwargs, config_kwargs


def load_frames(source: str = "mt5", start=None, end=None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(M1, H4) frames. MT5: the last M1_COUNT/H4_COUNT bars, as always.

    Dukascopy: M1 for [start, end) plus a short warm-up tail, and H4 from
    H4_COUNT bars before start - the same amount of structure context the
    MT5 run gets at its own first bar.
    """
    if source == "dukascopy":
        frames = get_frames(
            SYMBOL, ["M1", "H4"], start, end,
            warmup_bars={"M1": M1_TAIL_WINDOW + 100, "H4": H4_COUNT},
        )
        return frames["M1"], frames["H4"]
    if not mt5.initialize():
        raise RuntimeError(f"MT5 initialize failed: {mt5.last_error()}")
    try:
        mt5.symbol_select(SYMBOL, True)
        m1 = rates_to_frame(mt5.copy_rates_from_pos(SYMBOL, mt5.TIMEFRAME_M1, 0, M1_COUNT))
        h4 = rates_to_frame(mt5.copy_rates_from_pos(SYMBOL, mt5.TIMEFRAME_H4, 0, H4_COUNT))
    finally:
        mt5.shutdown()
    return m1, h4


def main():
    _apply_bar_override()
    import sys as _sys
    source, start, end = parse_source_args(_sys.argv[1:])
    strategy_cls, strategy_kwargs, config_kwargs = strategy_options(_sys.argv)

    m1, h4 = load_frames(source, start, end)
    print(f"XAUUSD M1 - {len(m1):,} candles ({m1.index[0]} -> {m1.index[-1]}) [{source}]")
    print(f"XAUUSD H4 - {len(h4):,} candles ({h4.index[0]} -> {h4.index[-1]})")

    config = BacktestConfig(**config_kwargs)

    strategy = Gold1MTFBacktest(h4, strategy_cls=strategy_cls, **strategy_kwargs)
    engine = BacktestEngine(config)

    started = time.perf_counter()
    # Dukascopy frames carry warm-up bars before --start; trade only from it.
    trade_start = start if source == "dukascopy" else None
    result = engine.run(m1, strategy, SYMBOL, trade_start_time=trade_start)
    elapsed = time.perf_counter() - started

    trades = result["trades"]
    report = compute_performance(trades, result["equity_curve"])
    exit_counts = trades["exit_reason"].value_counts().to_dict() if len(trades) else {}

    print(f"\nElapsed: {elapsed:.1f}s")
    print(f"\n--- {strategy_cls.name} full-history backtest ---")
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
        if strategy_cls is Gold2ZeroReversal:
            suffix = "_zero_reversal_light_confirm"
            if strategy_kwargs.get("allow_long") is False:
                suffix += "_short_only"
            elif strategy_kwargs.get("allow_short") is False:
                suffix += "_long_only"
            if "--skip-first-touch" in _sys.argv:
                suffix += "_skip_first_touch"
            if "--wider-target" in _sys.argv:
                suffix += "_wider_target"
            if "--tighter-stop" in _sys.argv:
                suffix += "_tighter_stop"
            if "--hit-and-run" in _sys.argv:
                suffix += "_hit_and_run"
        elif strategy_kwargs.get("long_zone_touch_limit") == 9999:
            suffix = "_long_only_unrestricted_touch"
        elif strategy_kwargs.get("long_zone_touch_limit") is not None:
            suffix = "_long_only_first_touch"
        elif strategy_kwargs.get("allow_long") is False:
            suffix = "_short_only"
        elif strategy_kwargs.get("allow_short") is False:
            suffix = "_long_only"
        else:
            suffix = ""
        if "--strict-impulse" in _sys.argv:
            suffix += "_strict_impulse"
        if "proximal_fraction" in strategy_kwargs:
            suffix += f"_pf{strategy_kwargs['proximal_fraction']:.2f}".replace(".", "")
        if strategy_kwargs.get("require_mtf_alignment"):
            suffix += "_mtf_align"
        out_path = Path(__file__).resolve().parent / f"gold_1_backtest_trades{suffix}.csv"
        if source == "dukascopy":
            out_path = output_dir("reference_gold_1") / (
                f"gold_1_backtest_trades{suffix}_dukascopy_{start:%Y%m%d}_{end:%Y%m%d}.csv"
            )
        trades.to_csv(out_path)
        print(f"\nTrades written to {out_path}")


if __name__ == "__main__":
    main()
