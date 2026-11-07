"""Re-validate the approved strategies on 10 years of Dukascopy history.

The strategies were designed and tuned on MT5 demo history from roughly
2021-11 onward, so 2016-01-01 .. 2021-10-31 is data they have never seen.
This harness runs each strategy through the SAME code path its reference
backtest uses - only the candles change - and reports the unseen and the
design period separately and per year.

Code paths (nothing below re-implements strategy, SL/TP or exit logic):
  carry_trade            scripts/backtest_carry_trade.py: make_config /
                         make_strategy / strategy_options, BacktestEngine on H1.
  gold_1                 scripts/backtest_gold_1.py: strategy_options("")
                         + its Gold1MTFBacktest adapter, BacktestEngine on M1.
  gold_2_zero_reversal   the same with --zero-reversal (class defaults = the
                         validated "step 7" config the live runner trades;
                         pass --reference-args=--hit-and-run to add the
                         reference script's optional early-exit/time-stop).
  rsi_bollinger_mean_reversion, support_resistance_rejection, macd_momentum,
  volatility_squeeze_breakout, ema_trend_following,
  adaptive_multi_timeframe_breakout
                         scripts/backtest_precision_sl_tp.py run_symbol(): the
                         live precision SL/TP plan, regime and zone gates,
                         MIN_RISK_REWARD and spread-vs-stop gates.

What the harness adds around those paths, each proven not to change a
decision (tests/test_validate_on_dukascopy.py, and the `equivalence`
command against the real reference adapter):
  * FastGold1MTFBacktest - the reference gold adapter with two pure
    computations answered from a cache instead of recomputed every M1 bar
    (the full-window NaN check, and the H4 trend/zone search that only
    changes when an H4 bar closes). Measured on XAUUSD 2025-03: 2.3 ms of
    strategy time per M1 bar for the reference adapter, 0.27 ms for this
    one, same decision on all 28,971 bars; a full engine year takes ~100 s.
  * Year (or N-month) chunks run as parallel processes, each with warm-up
    bars and an overlap before its own start; the merge hands over from one
    chunk to the next only at a bar where both runs are provably in the same
    state (flat, identical recent trades), and checks every trade in the
    overlap matches. A boundary that does not sync is an error, never a
    silent splice.

Engine-path live gates (default --gates live): the runner rejects a
strategy-own-plan signal whose R:R, measured from the live fill (ask for a
buy, bid for a sell), is below STRATEGY_MIN_RISK_REWARD.get(name,
MIN_RISK_REWARD), or whose spread is more than MAX_SPREAD_STOP_FRACTION of
the stop. The reference engine scripts never applied either; --gates none
reproduces them exactly. The precision path applies its own gates always.

Costs (realistic, slightly conservative; MT5 symbol_info is read once,
read-only, and used where its current spread is WORSE):
  spread  EURUSD 1.0, GBPUSD 1.4, USDJPY 1.2, AUDJPY 2.0 pips, XAUUSD 0.30 USD
  slip    0.3 pip FX, 0.10 USD gold
The data is BID. BacktestEngine charges spread_pips/2 at entry and nothing
at exit; on BID bars a real round trip pays one full spread (buys fill at
ask; sells exit at ask), so the default --spread-model full passes TWICE
the quoted spread to the engine - one full spread plus slippage per trade,
with SL/TP still triggered on the bid. --spread-model half reproduces the
engine's literal convention. The precision path is re-priced the same way:
its reference entry already includes half a spread, so each trade is
charged the other half plus slippage (see reprice_precision_trade).

Metrics are in R (profit / money at risk at the stop, after costs):
balance-independent, so chunking and lot rounding cannot move them. The
engine's own $ pnl restarts at 3,000 in every chunk and is kept only for
reference (engine_* columns).

Usage (run from backend/, each command must stay under ~9 minutes):
  python scripts/validate_on_dukascopy.py run --strategy carry_trade --run-name carry_audjpy
  python scripts/validate_on_dukascopy.py run --strategy gold_1 --run-name gold1 \\
      --start 2016-01-01 --end 2026-11-06 --chunk-months 6 --workers 8
  python scripts/validate_on_dukascopy.py run --strategy gold_1 --run-name gold1 --only-chunks 0-7
  python scripts/validate_on_dukascopy.py merge --run-name gold1
  python scripts/validate_on_dukascopy.py report --run-name gold1
  python scripts/validate_on_dukascopy.py equivalence --strategy gold_1 \\
      --start 2025-03-01 --end 2025-04-01
  python scripts/validate_on_dukascopy.py compare --a run_one --b run_two
Outputs: backend/data/validation/<run-name>/ (git-ignored): trades.csv,
summary.json, run_config.json, chunks/.
"""

from __future__ import annotations

import argparse
import json
import math
import platform
import subprocess
import sys
import time
import warnings
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

# pandas 2.3 + NumPy 2.5 warn on every pd.Timedelta(...) construction (a
# library-internal deprecation, not something this code does); it would bury
# the chunk logs. Nothing else is silenced.
warnings.filterwarnings(
    "ignore", message="The 'generic' unit for NumPy timedelta", category=DeprecationWarning
)

SCRIPTS_DIR = Path(__file__).resolve().parent
BACKEND_DIR = SCRIPTS_DIR.parent
sys.path.insert(0, str(BACKEND_DIR))
sys.path.insert(0, str(SCRIPTS_DIR))

import backtest_carry_trade as carry_ref  # noqa: E402
import backtest_gold_1 as gold_ref  # noqa: E402
import backtest_precision_sl_tp as precision_ref  # noqa: E402
from history_source import (  # noqa: E402
    VERIFIED_SYMBOLS,
    get_frame,
    output_dir,
    to_utc_timestamp,
)

from ai_trading_engine.backtest.engine import BacktestConfig, BacktestEngine  # noqa: E402
from ai_trading_engine.indicators.technical import clear_indicator_cache  # noqa: E402
from ai_trading_engine.strategies.base import Direction, Strategy  # noqa: E402
from app.services.ai_strategy_schedule import STRATEGY_SCHEDULES  # noqa: E402

# ---------------------------------------------------------------------------
# Fixed facts of this validation
# ---------------------------------------------------------------------------

DATASET_START = pd.Timestamp("2016-01-01", tz="UTC")
DESIGN_START = pd.Timestamp("2021-11-01", tz="UTC")  # unseen = [2016-01-01, 2021-11-01)
DEFAULT_END = pd.Timestamp("2026-11-06", tz="UTC")  # data runs to 2026-11-05
CONTEXT_FROM = pd.Timestamp("2000-01-01", tz="UTC")  # "all context history there is"

# Mirrors of scripts/ai_demo_learning_runner.py (importing the runner pulls in
# the whole live stack). tests/test_validate_on_dukascopy.py parses the
# runner source and fails if these drift.
MIN_RISK_REWARD = 1.50
STRATEGY_MIN_RISK_REWARD = {"gold_2_zero_reversal": 1.25}
MAX_SPREAD_STOP_FRACTION = 0.15

# (spread pips, slippage pips). Gold pip = 0.10 USD: 0.30 USD spread, 0.10 slip.
DEFAULT_COSTS: dict[str, tuple[float, float]] = {
    "EURUSD": (1.0, 0.3),
    "GBPUSD": (1.4, 0.3),
    "USDJPY": (1.2, 0.3),
    "AUDJPY": (2.0, 0.3),
    "XAUUSD": (3.0, 1.0),
}

# carry_trade's validated AUDJPY run (carry_trade_backtest_trades_AUDJPY_
# stop45.csv) used these raw MT5 points; MT5 symbol_info reads the same
# today. They are applied to every year, as the reference does - which
# credits 2016-2021 with a carry that did not exist then (see summary
# "swap_R" vs "price_R": the price-only figures are the honest bound).
CARRY_SWAP_POINTS = {"AUDJPY": (5.6, -12.8)}

GATE_A = {"min_trades": 100, "min_profit_factor": 1.2}
BOOTSTRAP_RESAMPLES = 10_000
BOOTSTRAP_SEED = 20261107
FIXED_FRACTION_RISK_PCT = 0.25  # every reference config risks 0.25% a trade


@dataclass(frozen=True)
class StrategySpec:
    name: str
    kind: str  # "engine" or "precision"
    primary_tf: str
    context_tf: str | None
    default_symbol: str
    reference_args: tuple[str, ...] = ()
    # Chunk geometry: overlap before a chunk's own start, how long a zone /
    # strategy state lives (for the sync check), and how far past its end a
    # chunk may run so its last trade can close.
    overlap_days: int = 30
    state_life_days: int = 0
    pad_days: int = 30
    default_chunk_months: int = 12


ENGINE_SPECS = {
    "carry_trade": StrategySpec(
        "carry_trade",
        "engine",
        "H1",
        None,
        "AUDJPY",
        ("--stop-atr-mult=4.5",),
        overlap_days=120,
        state_life_days=0,
        pad_days=240,
        # One chunk would be exact by construction, but the engine hands
        # carry the whole growing H1 window (O(n^2)): ~5 min for 10 years.
        # Year chunks were checked identical to one run (2018-2020, 101
        # trades, max |dR| = 0) and the merge re-checks every boundary.
        default_chunk_months=12,
    ),
    "gold_1": StrategySpec(
        "gold_1",
        "engine",
        "M1",
        "H4",
        "XAUUSD",
        (),
        overlap_days=30,
        state_life_days=10,
        pad_days=10,
        # 0.3-1.0 ms per M1 bar depending on the regime: half-years keep a
        # chunk near 1-2 min and a 10-year run inside three waves.
        default_chunk_months=6,
    ),
    "gold_2_zero_reversal": StrategySpec(
        "gold_2_zero_reversal",
        "engine",
        "M1",
        "H4",
        "XAUUSD",
        ("--zero-reversal",),
        overlap_days=30,
        state_life_days=10,
        pad_days=10,
        # 0.3-1.0 ms per M1 bar depending on the regime: half-years keep a
        # chunk near 1-2 min and a 10-year run inside three waves.
        default_chunk_months=6,
    ),
}
PRECISION_SPECS = {
    name: StrategySpec(
        name,
        "precision",
        primary_tf,
        context_tf,
        "EURUSD",
        overlap_days=90 if primary_tf == "H1" else 30,
        pad_days=365 if primary_tf == "H1" else 180,
        # M5 runs ~4 min per symbol-year (the strategy recomputes its
        # indicators on a 400-bar slice every bar); half-years keep a
        # 10-year run inside three waves of 8 workers.
        default_chunk_months=6 if primary_tf == "M5" else 12,
    )
    for name, (_, primary_tf, context_tf) in precision_ref.STRATEGIES.items()
}
SPECS: dict[str, StrategySpec] = {**ENGINE_SPECS, **PRECISION_SPECS}


def pip_size_for(symbol: str) -> float:
    return carry_ref.pip_size_for(symbol)


# ---------------------------------------------------------------------------
# Decision-preserving speed-up of the reference gold adapter
# ---------------------------------------------------------------------------


class _PrefixNaN:
    """Answers validate_data() for any contiguous slice of one frame in O(log n)."""

    COLUMNS = ["open", "high", "low", "close"]

    def __init__(self, frame: pd.DataFrame):
        self.index = frame.index
        self.prices = frame[self.COLUMNS].to_numpy(dtype=float)
        nan_rows = np.isnan(self.prices).any(axis=1)
        self.nan_cumulative = np.concatenate(([0], np.cumsum(nan_rows)))

    def slice_bounds(self, df: pd.DataFrame) -> tuple[int, int] | None:
        if len(df) == 0:
            return None
        first = int(self.index.searchsorted(df.index[0]))
        last = int(self.index.searchsorted(df.index[-1]))
        if (
            last >= len(self.index)
            or self.index[first] != df.index[0]
            or self.index[last] != df.index[-1]
            or last - first + 1 != len(df)
        ):
            return None  # not a contiguous slice of the bound frame
        edges = df[self.COLUMNS].iloc[[0, -1]].to_numpy(dtype=float)
        if not np.array_equal(edges, self.prices[[first, last]], equal_nan=True):
            return None  # same timestamps, different prices: some other frame
        return first, last

    def validate(self, df: pd.DataFrame, min_bars: int) -> bool | None:
        bounds = self.slice_bounds(df)
        if bounds is None:
            return None
        first, last = bounds
        if len(df) < min_bars:
            return False
        return bool(self.nan_cumulative[last + 1] - self.nan_cumulative[first] == 0)


class FastGold1MTFBacktest(gold_ref.Gold1MTFBacktest):
    """backtest_gold_1.Gold1MTFBacktest, unchanged logic, cached pure parts.

    1. validate_data(): the reference checks the WHOLE growing M1 window for
       NaN every bar (O(n) per bar). For a window that is a slice of the
       frame bound with bind_primary(), the same answer comes from a
       cumulative NaN count. Applied to the adapter and to the wrapped
       strategy (whose own check sees the 220-bar tail).
    2. _h4_trend() / _find_zone(): pure functions of the H4 context, which
       is always self.h4.iloc[:k]; cached per k (and direction). k only
       changes when an H4 bar closes, i.e. every 240 M1 bars.
    Anything that is not a slice/prefix of the bound frames falls through
    to the original methods.
    """

    def __init__(self, h4: pd.DataFrame, strategy_cls=gold_ref.Gold1SupplyDemand, **kwargs):
        super().__init__(h4, strategy_cls=strategy_cls, **kwargs)
        self._primary_nan: _PrefixNaN | None = None
        self._h4_first = self.h4.index[0] if len(self.h4) else None
        self._trend_cache: dict[int, object] = {}
        self._zone_cache: dict[tuple[int, str], object] = {}
        base = self.base
        original_trend = base._h4_trend
        original_zone = base._find_zone
        original_validate = base.validate_data

        def h4_trend(structure_df):
            key = self._h4_prefix_len(structure_df)
            if key is None:
                return original_trend(structure_df)
            if key not in self._trend_cache:
                self._trend_cache[key] = original_trend(structure_df)
            return self._trend_cache[key]

        def find_zone(structure_df, direction):
            length = self._h4_prefix_len(structure_df)
            if length is None:
                return original_zone(structure_df, direction)
            key = (length, direction)
            if key not in self._zone_cache:
                self._zone_cache[key] = original_zone(structure_df, direction)
            return self._zone_cache[key]

        def validate_data(df):
            if self._primary_nan is not None:
                answer = self._primary_nan.validate(df, base.min_bars_required)
                if answer is not None:
                    return answer
            return original_validate(df)

        base._h4_trend = h4_trend
        base._find_zone = find_zone
        base.validate_data = validate_data

    def bind_primary(self, primary: pd.DataFrame) -> FastGold1MTFBacktest:
        self._primary_nan = _PrefixNaN(primary)
        return self

    def _h4_prefix_len(self, structure_df: pd.DataFrame) -> int | None:
        length = len(structure_df)
        if (
            length == 0
            or length > len(self.h4)
            or structure_df.index[0] != self._h4_first
            or structure_df.index[-1] != self.h4.index[length - 1]
        ):
            return None
        return length

    def validate_data(self, df: pd.DataFrame) -> bool:
        if self._primary_nan is not None:
            answer = self._primary_nan.validate(df, self.min_bars_required)
            if answer is not None:
                return answer
        return super().validate_data(df)


# ---------------------------------------------------------------------------
# Strategy wrappers: live gates and the chunk's entry window
# ---------------------------------------------------------------------------


class _Delegate(Strategy):
    def __init__(self, base: Strategy):
        self.base = base
        self.name = base.name
        self.suitable_regimes = getattr(base, "suitable_regimes", Strategy.suitable_regimes)
        self.min_bars_required = base.min_bars_required


class LiveGates(_Delegate):
    """The runner's post-plan gates for strategy-own-plan strategies.

    Live (ai_demo_learning_runner.py, "VERIFY PRECISION GEOMETRY AGAIN" ->
    "SPREAD VS FINAL STRUCTURAL STOP"): fill = ask for a buy, bid for a sell;
    reject unless sl < fill < tp (mirrored for sells), R:R from the fill >=
    the strategy's floor, and spread / stop distance <= 15%. On BID bars the
    signal's entry is the bid, so a buy fills at entry + spread.
    """

    def __init__(
        self,
        base: Strategy,
        *,
        strategy_name: str,
        spread_price: float,
        count_from: pd.Timestamp | None = None,
    ):
        super().__init__(base)
        self.spread_price = float(spread_price)
        self.min_rr = STRATEGY_MIN_RISK_REWARD.get(strategy_name, MIN_RISK_REWARD)
        self.count_from = count_from
        self.counts: Counter = Counter()

    def generate_signal(self, df: pd.DataFrame, symbol: str):
        signal = self.base.generate_signal(df, symbol)
        if signal is None:
            return None
        counted = self.count_from is None or df.index[-1] >= self.count_from
        if counted:
            self.counts["signals"] += 1
        long = signal.direction == Direction.LONG
        fill = signal.entry_price + (self.spread_price if long else 0.0)
        sl, tp = float(signal.stop_loss), float(signal.take_profit)
        geometry_ok = (sl < fill < tp) if long else (tp < fill < sl)
        reason = None
        if not geometry_ok:
            reason = "geometry"
        else:
            risk = abs(fill - sl)
            if risk <= 0 or abs(tp - fill) <= 0:
                reason = "geometry"
            elif abs(tp - fill) / risk < self.min_rr:
                reason = "rr_floor"
            elif self.spread_price > 0 and self.spread_price / risk > MAX_SPREAD_STOP_FRACTION:
                reason = "spread_vs_stop"
        if reason is not None:
            if counted:
                self.counts[f"rejected_{reason}"] += 1
            return None
        if counted:
            self.counts["passed"] += 1
        return signal


class EntryWindow(_Delegate):
    """No new entries at or after entry_end; open trades still run to exit."""

    def __init__(self, base: Strategy, entry_end: pd.Timestamp):
        super().__init__(base)
        self.entry_end = entry_end

    def generate_signal(self, df: pd.DataFrame, symbol: str):
        if df.index[-1] >= self.entry_end:
            return None
        return self.base.generate_signal(df, symbol)


# ---------------------------------------------------------------------------
# Costs
# ---------------------------------------------------------------------------


@dataclass
class Costs:
    symbol: str
    spread_pips: float
    slippage_pips: float
    spread_model: str  # "full" | "half"
    pip_size: float
    source: dict = field(default_factory=dict)

    @property
    def spread_price(self) -> float:
        return self.spread_pips * self.pip_size

    @property
    def slippage_price(self) -> float:
        return self.slippage_pips * self.pip_size

    @property
    def engine_spread_pips(self) -> float:
        return self.spread_pips * (2.0 if self.spread_model == "full" else 1.0)


def mt5_spread_pips(symbol: str) -> dict:
    """Read-only symbol_info snapshot; {} when no terminal is reachable."""
    try:
        import MetaTrader5 as mt5
    except ImportError:
        return {}
    try:
        if not mt5.initialize():
            return {"error": str(mt5.last_error())}
        try:
            info = mt5.symbol_info(symbol)
        finally:
            mt5.shutdown()
    except Exception as exc:  # a missing/odd terminal must not stop a backtest
        return {"error": repr(exc)}
    if info is None:
        return {"error": "symbol_info returned None"}
    return {
        "spread_points": int(info.spread),
        "point": float(info.point),
        "spread_pips": float(info.spread) * float(info.point) / pip_size_for(symbol),
        "swap_long_points": float(info.swap_long),
        "swap_short_points": float(info.swap_short),
        "contract_size": float(info.trade_contract_size),
        "read_at_utc": pd.Timestamp.now(tz="UTC").isoformat(),
    }


def resolve_costs(
    symbol: str,
    *,
    spread_model: str,
    spread_pips: float | None,
    slippage_pips: float | None,
    use_mt5: bool,
) -> Costs:
    default_spread, default_slip = DEFAULT_COSTS[symbol]
    source = {"default_spread_pips": default_spread, "default_slippage_pips": default_slip}
    spread = default_spread if spread_pips is None else float(spread_pips)
    if use_mt5 and spread_pips is None:
        snapshot = mt5_spread_pips(symbol)
        source["mt5"] = snapshot
        mt5_pips = snapshot.get("spread_pips")
        if mt5_pips is not None and mt5_pips > spread:
            spread = mt5_pips
            source["spread_from"] = "mt5 (worse than default)"
    source.setdefault("spread_from", "override" if spread_pips is not None else "default")
    slip = default_slip if slippage_pips is None else float(slippage_pips)
    return Costs(symbol, spread, slip, spread_model, pip_size_for(symbol), source)


# ---------------------------------------------------------------------------
# One chunk
# ---------------------------------------------------------------------------


@dataclass
class ChunkPlan:
    index: int
    own_start: pd.Timestamp  # first bar this chunk is the truth for
    trade_start: pd.Timestamp  # first bar it may trade (own_start - overlap)
    entry_end: pd.Timestamp  # no new entries at or after
    data_end: pd.Timestamp
    is_last: bool

    def to_json(self) -> dict:
        return {
            k: (v.isoformat() if isinstance(v, pd.Timestamp) else v)
            for k, v in asdict(self).items()
        }

    @classmethod
    def from_json(cls, data: dict) -> ChunkPlan:
        values = dict(data)
        for key in ("own_start", "trade_start", "entry_end", "data_end"):
            values[key] = pd.Timestamp(values[key])
        return cls(**values)


def plan_chunks(
    spec: StrategySpec, start: pd.Timestamp, end: pd.Timestamp, chunk_months: int
) -> list[ChunkPlan]:
    if chunk_months <= 0:
        bounds = [start, end]
    else:
        first = start.normalize().replace(day=1)
        cuts = pd.date_range(first, end, freq=f"{chunk_months}MS", tz="UTC")
        bounds = [start] + [cut for cut in cuts if start < cut < end] + [end]
    chunks = []
    for k in range(len(bounds) - 1):
        own_start, entry_end = bounds[k], bounds[k + 1]
        is_last = k == len(bounds) - 2
        trade_start = own_start if k == 0 else own_start - pd.Timedelta(days=spec.overlap_days)
        data_end = end if is_last else min(end, entry_end + pd.Timedelta(days=spec.pad_days))
        chunks.append(ChunkPlan(k, own_start, trade_start, entry_end, data_end, is_last))
    return chunks


def build_engine_run(
    spec: StrategySpec,
    symbol: str,
    plan: ChunkPlan,
    costs: Costs,
    gates: str,
    reference_args: list[str],
    swaps: tuple[float, float] | None,
):
    """(primary frame, wrapped strategy, BacktestConfig, gate wrapper or None)."""
    if spec.name == "carry_trade":
        strategy_kwargs, _ = carry_ref.strategy_options(["carry"] + reference_args)
        swap_long, swap_short = swaps
        config = carry_ref.make_config(
            symbol,
            swap_long,
            swap_short,
            spread_pips=costs.engine_spread_pips,
            slippage_pips=costs.slippage_pips,
        )
        primary = get_frame(
            symbol,
            "H1",
            plan.trade_start,
            plan.data_end,
            warmup_bars=carry_ref.DUKASCOPY_WARMUP_BARS,
        )
        strategy: Strategy = carry_ref.make_strategy(symbol, swap_long, swap_short, strategy_kwargs)
    else:
        strategy_cls, strategy_kwargs, config_kwargs = gold_ref.strategy_options(
            ["gold"] + reference_args
        )
        config_kwargs = dict(config_kwargs)
        config_kwargs.update(
            spread_pips=costs.engine_spread_pips, slippage_pips=costs.slippage_pips
        )
        config = BacktestConfig(**config_kwargs)
        if config.pip_size != costs.pip_size:
            raise RuntimeError(f"pip size mismatch {config.pip_size} vs {costs.pip_size}")
        primary = get_frame(
            symbol, "M1", plan.trade_start, plan.data_end, warmup_bars=gold_ref.M1_TAIL_WINDOW + 100
        )
        h4 = get_frame(symbol, "H4", CONTEXT_FROM, plan.data_end)
        strategy = FastGold1MTFBacktest(h4, strategy_cls=strategy_cls, **strategy_kwargs)
        strategy.bind_primary(primary)
        if strategy.name != spec.name:
            raise RuntimeError(f"reference args built {strategy.name}, expected {spec.name}")

    gate_wrapper = None
    if gates == "live":
        gate_wrapper = LiveGates(
            strategy,
            strategy_name=spec.name,
            spread_price=costs.spread_price,
            count_from=plan.own_start,
        )
        strategy = gate_wrapper
    strategy = EntryWindow(strategy, plan.entry_end)
    return primary, strategy, config, gate_wrapper


def engine_trades_frame(trades: pd.DataFrame, config: BacktestConfig) -> pd.DataFrame:
    if trades is None or len(trades) == 0:
        return empty_trades()
    frame = trades.reset_index()
    risk_money = frame["risk_distance"] / config.pip_size * config.pip_value_per_lot * frame["lots"]
    swap = frame["swap_accrued"].astype(float) if "swap_accrued" in frame else 0.0
    out = pd.DataFrame(
        {
            "entry_time": pd.to_datetime(frame["entry_time"], utc=True),
            "exit_time": pd.to_datetime(frame["exit_time"], utc=True),
            "direction": frame["direction"],
            "entry_price": frame["entry_price"].astype(float),
            "stop_loss": frame["stop_loss"].astype(float),
            "take_profit": frame["take_profit"].astype(float),
            "exit_price": frame["exit_price"].astype(float),
            "exit_reason": frame["exit_reason"],
            "risk_distance": frame["risk_distance"].astype(float),
            "R": frame["pnl"].astype(float) / risk_money,
            "swap_R": swap / risk_money,
            "engine_lots": frame["lots"].astype(float),
            "engine_pnl": frame["pnl"].astype(float),
            "setup_reason": frame.get("setup_reason", ""),
        }
    )
    out["price_R"] = out["R"] - out["swap_R"]
    return out


def reprice_precision_trade(trade: dict, costs: Costs) -> dict:
    """Net R for one backtest_precision_sl_tp trade.

    The reference entry is close +/- half the spread and its r_multiple is
    the plan geometry from there (rr on TP, -1 on SL). On BID bars a round
    trip costs one full spread plus slippage, so the fill moves by the other
    half spread plus slippage (or by slippage only with --spread-model half)
    and R is measured from that fill to the same SL/TP exit.
    """
    long = trade["direction"] == "long"
    sign = 1.0 if long else -1.0
    extra = costs.slippage_price + (
        trade["spread_price"] / 2.0 if costs.spread_model == "full" else 0.0
    )
    fill = trade["entry"] + sign * extra
    exit_price = trade["stop_loss"] if trade["exit_reason"] == "sl" else trade["take_profit"]
    risk = abs(fill - trade["stop_loss"])
    r_net = sign * (exit_price - fill) / risk
    return {
        "entry_time": pd.Timestamp(trade["entry_time"]),
        "exit_time": pd.Timestamp(trade["exit_time"]),
        "direction": trade["direction"],
        "entry_price": fill,
        "stop_loss": trade["stop_loss"],
        "take_profit": trade["take_profit"],
        "exit_price": exit_price,
        "exit_reason": "stop_loss" if trade["exit_reason"] == "sl" else "take_profit",
        "risk_distance": risk,
        "R": r_net,
        "swap_R": 0.0,
        "price_R": r_net,
        "gross_R_reference": trade["r_multiple"],
        "plan_rr": trade["rr"],
        "minutes_to_exit": trade["minutes_to_exit"],
    }


TRADE_COLUMNS = [
    "entry_time",
    "exit_time",
    "direction",
    "entry_price",
    "stop_loss",
    "take_profit",
    "exit_price",
    "exit_reason",
    "risk_distance",
    "R",
    "swap_R",
    "price_R",
]


def empty_trades() -> pd.DataFrame:
    frame = pd.DataFrame({column: [] for column in TRADE_COLUMNS})
    for column in ("entry_time", "exit_time"):
        frame[column] = pd.to_datetime(frame[column], utc=True)
    return frame


def run_chunk(
    spec: StrategySpec,
    symbol: str,
    plan: ChunkPlan,
    costs: Costs,
    *,
    gates: str,
    reference_args: list[str],
    swaps,
    context_join: str,
) -> tuple[pd.DataFrame, dict]:
    started = time.perf_counter()
    meta: dict = {"plan": plan.to_json()}
    if spec.kind == "engine":
        primary, strategy, config, gate_wrapper = build_engine_run(
            spec, symbol, plan, costs, gates, reference_args, swaps
        )
        meta["primary_bars"] = len(primary)
        meta["primary_first"] = primary.index[0].isoformat() if len(primary) else None
        result = BacktestEngine(config).run(
            primary, strategy, symbol, trade_start_time=plan.trade_start
        )
        trades = engine_trades_frame(result["trades"], config)
        meta["gate_counts_own_period"] = dict(gate_wrapper.counts) if gate_wrapper else None
        meta["engine_config"] = asdict(config)
    else:
        precision_ref.CONTEXT_JOIN = context_join
        primary = get_frame(
            symbol,
            spec.primary_tf,
            plan.trade_start,
            plan.data_end,
            warmup_bars=precision_ref.DUKASCOPY_PRIMARY_WARMUP,
        )
        context = get_frame(
            symbol,
            spec.context_tf,
            plan.trade_start,
            plan.data_end,
            warmup_bars=precision_ref.LOOKBACK + 10,
        )
        meta["primary_bars"] = len(primary)
        result = precision_ref.run_symbol(
            symbol,
            spec.name,
            None,
            None,
            None,
            trade_start=plan.trade_start,
            trade_end=plan.entry_end,
            frames=(primary, context),
            spread_pips=costs.spread_pips,
        )
        rows = [reprice_precision_trade(trade, costs) for trade in result["trades"]]
        trades = pd.DataFrame(rows) if rows else empty_trades()
        if rows:
            for column in ("entry_time", "exit_time"):
                trades[column] = pd.to_datetime(trades[column], utc=True)
        meta["gate_counts_incl_overlap"] = {
            **result["counters"],
            **{f"plan_reject_{k}": v for k, v in result["reject_reasons"].items()},
        }
        meta["context_join"] = context_join
    meta["trades"] = int(len(trades))
    meta["elapsed_s"] = round(time.perf_counter() - started, 2)
    return trades, meta


# ---------------------------------------------------------------------------
# Merge chunks: hand over only where both runs are provably in the same state
# ---------------------------------------------------------------------------


class ChunkSyncError(RuntimeError):
    pass


def _trade_key(row) -> tuple:
    def price(value):
        return float(f"{float(value):.10g}")

    return (
        pd.Timestamp(row.entry_time),
        pd.Timestamp(row.exit_time),
        row.direction,
        row.exit_reason,
        price(row.entry_price),
        price(row.stop_loss),
        price(row.take_profit),
    )


def _keys(trades: pd.DataFrame) -> list[tuple]:
    return [_trade_key(row) for row in trades.itertuples(index=False)]


def _flat(trades: pd.DataFrame, moment: pd.Timestamp) -> bool:
    """No position open at the engine's entry decision on bar `moment`.

    The engine closes exits first and may enter on the same bar, so a trade
    occupies the decision points strictly between its entry and exit bars.
    """
    if len(trades) == 0:
        return True
    return not bool(((trades["entry_time"] < moment) & (trades["exit_time"] > moment)).any())


def _overlapping(trades: pd.DataFrame, lo: pd.Timestamp, hi: pd.Timestamp) -> pd.DataFrame:
    """Trades holding a position at any decision point in [lo, hi)."""
    return trades[(trades["entry_time"] < hi) & (trades["exit_time"] > lo)]


def stitch(
    merged: pd.DataFrame, chunk: pd.DataFrame, plan: ChunkPlan, state_life: pd.Timedelta
) -> tuple[pd.DataFrame, dict]:
    """Hand over from `merged` (truth up to plan.own_start) to `chunk`.

    Sync time tau: both runs flat at tau, tau late enough that any strategy
    state alive at tau was created after the chunk started, and (when that
    state exists) identical positions over the state's lifetime before tau.
    Every trade from tau up to own_start must then match exactly.
    """
    earliest = plan.trade_start + 2 * state_life
    lo, hi = earliest, plan.own_start
    candidates = {lo, hi}
    for frame in (merged, chunk):
        for column in ("entry_time", "exit_time"):
            values = frame[column]
            candidates.update(values[(values >= lo) & (values <= hi)].tolist())
    tried = []
    for tau in sorted(pd.Timestamp(c) for c in candidates):
        if not (_flat(merged, tau) and _flat(chunk, tau)):
            continue
        if state_life > pd.Timedelta(0):
            window_lo = tau - state_life
            if _keys(_overlapping(merged, window_lo, tau)) != _keys(
                _overlapping(chunk, window_lo, tau)
            ):
                tried.append((tau.isoformat(), "positions differ inside the state window"))
                continue
        truth_after = merged[merged["entry_time"] >= tau]
        chunk_overlap = chunk[(chunk["entry_time"] >= tau) & (chunk["entry_time"] < plan.own_start)]
        if _keys(truth_after) != _keys(chunk_overlap):
            tried.append((tau.isoformat(), "trades after tau differ"))
            continue
        result = pd.concat(
            [merged[merged["entry_time"] < tau], chunk[chunk["entry_time"] >= tau]],
            ignore_index=True,
        )
        return result, {
            "chunk": plan.index,
            "sync_time": tau.isoformat(),
            "matched_overlap_trades": int(len(chunk_overlap)),
            "rejected_candidates": tried,
        }
    raise ChunkSyncError(
        f"chunk {plan.index}: no sync point in [{lo}, {hi}] (tried {tried[:5]}); "
        "increase the overlap (--overlap-days) and rerun this chunk"
    )


def merge_chunks(spec: StrategySpec, chunk_results: list[tuple[ChunkPlan, pd.DataFrame, dict]]):
    chunk_results = sorted(chunk_results, key=lambda item: item[0].index)
    merged = None
    syncs = []
    for plan, trades, meta in chunk_results:
        trades = trades.copy()
        trades["chunk"] = plan.index
        if not plan.is_last and spec.kind == "precision":
            if meta.get("gate_counts_incl_overlap", {}).get("no_exit", 0):
                raise ChunkSyncError(
                    f"chunk {plan.index}: a trade never reached SL/TP before its data end; "
                    "raise pad_days for this strategy"
                )
        if merged is None:
            merged = trades
            continue
        merged, info = stitch(merged, trades, plan, pd.Timedelta(days=spec.state_life_days))
        syncs.append(info)
    if merged is None:
        merged = empty_trades()
    last_index = chunk_results[-1][0].index if chunk_results else 0
    artificial = merged[(merged["exit_reason"] == "end_of_test") & (merged["chunk"] != last_index)]
    if len(artificial):
        raise ChunkSyncError(
            f"{len(artificial)} trade(s) closed by a chunk's end of data; raise pad_days"
        )
    merged = merged.sort_values("entry_time", kind="stable").reset_index(drop=True)
    overlap = merged["entry_time"].iloc[1:].to_numpy() < merged["exit_time"].iloc[:-1].to_numpy()
    if len(merged) > 1 and overlap.any():
        raise ChunkSyncError("merged trades overlap in time - a one-position engine cannot do that")
    return merged, syncs


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------


def profit_factor(r: np.ndarray) -> float | None:
    if len(r) == 0:
        return None
    gains = r[r > 0].sum()
    losses = -r[r < 0].sum()
    if losses == 0:
        return math.inf if gains > 0 else None
    return float(gains / losses)


def bootstrap_pf(r: np.ndarray, resamples: int, seed: int) -> dict | None:
    if len(r) < 2:
        return None
    rng = np.random.default_rng(seed)
    pfs = np.empty(resamples)
    chunk = max(1, 2_000_000 // len(r))
    done = 0
    while done < resamples:
        take = min(chunk, resamples - done)
        sample = r[rng.integers(0, len(r), size=(take, len(r)))]
        gains = np.where(sample > 0, sample, 0.0).sum(axis=1)
        losses = -np.where(sample < 0, sample, 0.0).sum(axis=1)
        with np.errstate(divide="ignore", invalid="ignore"):
            pfs[done : done + take] = np.where(losses > 0, gains / losses, np.inf)
        done += take
    # inverted_cdf picks real resample values (no interpolation), so a
    # resample with no losing trade (PF = inf) cannot turn a bound into NaN.
    low, median, high = np.percentile(pfs, [2.5, 50, 97.5], method="inverted_cdf")
    return {
        "resamples": resamples,
        "seed": seed,
        "method": "percentile bootstrap over trades (iid resampling with replacement)",
        "pf_ci95_low": _num(float(low)),
        "pf_median": _num(float(median)),
        "pf_ci95_high": _num(float(high)),
        "share_resamples_without_losses": float(np.isinf(pfs).mean()),
        "share_resamples_pf_below_1": float((pfs < 1.0).mean()),
        "share_resamples_pf_below_1_2": float((pfs < 1.2).mean()),
    }


def _num(value):
    if value is None:
        return None
    if isinstance(value, float) and math.isinf(value):
        return "inf"
    return float(value)


def stats_for(trades: pd.DataFrame, *, bootstrap: int = 0, seed: int = BOOTSTRAP_SEED) -> dict:
    ordered = trades.sort_values(["exit_time", "entry_time"], kind="stable")
    r = ordered["R"].to_numpy(dtype=float)
    n = len(r)
    if n == 0:
        return {"trades": 0}
    cumulative = np.cumsum(r)
    peaks = np.maximum.accumulate(np.concatenate(([0.0], cumulative)))[1:]
    max_dd_r = float((peaks - cumulative).max())
    equity = np.cumprod(1.0 + FIXED_FRACTION_RISK_PCT / 100.0 * r)
    equity_peaks = np.maximum.accumulate(np.concatenate(([1.0], equity)))[1:]
    max_dd_pct = float(((equity_peaks - equity) / equity_peaks).max() * 100.0)
    out = {
        "trades": n,
        "wins": int((r > 0).sum()),
        "win_rate": float((r > 0).mean()),
        "profit_factor": _num(profit_factor(r)),
        "expectancy_R": float(r.mean()),
        "net_R": float(r.sum()),
        "avg_win_R": float(r[r > 0].mean()) if (r > 0).any() else None,
        "avg_loss_R": float(r[r < 0].mean()) if (r < 0).any() else None,
        "max_drawdown_R": max_dd_r,
        "max_drawdown_pct_at_0_25pct_risk": max_dd_pct,
        "return_pct_at_0_25pct_risk": float((equity[-1] - 1.0) * 100.0),
        "exit_reasons": {str(k): int(v) for k, v in ordered["exit_reason"].value_counts().items()},
    }
    if "swap_R" in ordered and ordered["swap_R"].abs().sum() > 0:
        price_r = ordered["price_R"].to_numpy(dtype=float)
        out["swap_R_total"] = float(ordered["swap_R"].sum())
        out["price_only"] = {
            "profit_factor": _num(profit_factor(price_r)),
            "expectancy_R": float(price_r.mean()),
            "net_R": float(price_r.sum()),
        }
    if bootstrap:
        out["bootstrap"] = bootstrap_pf(r, bootstrap, seed)
    return out


def split_of(entry_times: pd.Series) -> np.ndarray:
    return np.where(entry_times < DESIGN_START, "unseen", "design")


def per_year(trades: pd.DataFrame) -> list[dict]:
    """One row per (entry year, split): 2021 appears twice, Jan-Oct unseen
    and Nov-Dec design, so no row mixes the two periods."""
    rows = []
    if len(trades) == 0:
        return rows
    keys = [
        trades["entry_time"].dt.year.rename("year"),
        pd.Series(split_of(trades["entry_time"]), index=trades.index, name="split"),
    ]
    for (year, split), group in trades.groupby(keys, sort=True):
        stats = stats_for(group)
        rows.append(
            {
                "year": int(year),
                "split": str(split),
                "trades": stats["trades"],
                "win_rate": stats["win_rate"],
                "profit_factor": stats["profit_factor"],
                "expectancy_R": stats["expectancy_R"],
                "net_R": stats["net_R"],
                "max_drawdown_R": stats["max_drawdown_R"],
            }
        )
    rows.sort(key=lambda row: (row["year"], row["split"] != "unseen"))
    return rows


def gate_a(trades: pd.DataFrame, stats: dict) -> dict:
    """Gate A on a trade set: >=100 trades, PF >= 1.2 after costs, and no
    single year carrying all the profit (the rest still net positive)."""
    net_by_year: dict[int, float] = {}
    for row in per_year(trades):
        net_by_year[row["year"]] = net_by_year.get(row["year"], 0.0) + row["net_R"]
    best_year = max(net_by_year, key=net_by_year.get) if net_by_year else None
    rest = (
        sum(v for y, v in net_by_year.items() if y != best_year) if best_year is not None else None
    )
    pf = stats.get("profit_factor")
    pf_value = math.inf if pf == "inf" else pf
    checks = {
        "min_trades": {
            "value": stats.get("trades", 0),
            "need": GATE_A["min_trades"],
            "pass": stats.get("trades", 0) >= GATE_A["min_trades"],
        },
        "profit_factor": {
            "value": pf,
            "need": GATE_A["min_profit_factor"],
            "pass": pf_value is not None and pf_value >= GATE_A["min_profit_factor"],
        },
        "not_one_year": {
            "best_year": best_year,
            "best_year_net_R": net_by_year.get(best_year) if best_year is not None else None,
            "net_R_without_best_year": rest,
            "pass": rest is not None and rest > 0,
        },
    }
    return {"pass": all(c["pass"] for c in checks.values()), "checks": checks}


def summarize(
    trades: pd.DataFrame,
    run_config: dict,
    chunk_metas: list[dict],
    syncs: list[dict],
    *,
    resamples: int,
    seed: int,
) -> dict:
    trades = trades.sort_values("entry_time", kind="stable").reset_index(drop=True)
    unseen = trades[trades["entry_time"] < DESIGN_START]
    design = trades[trades["entry_time"] >= DESIGN_START]
    splits = {
        "full": stats_for(trades, bootstrap=resamples, seed=seed),
        "unseen_2016_01_to_2021_10": stats_for(unseen, bootstrap=resamples, seed=seed),
        "design_2021_11_onward": stats_for(design, bootstrap=resamples, seed=seed),
    }
    gate_counts: Counter = Counter()
    for meta in chunk_metas:
        gate_counts.update(meta.get("gate_counts_own_period") or {})
        gate_counts.update(meta.get("gate_counts_incl_overlap") or {})
    return {
        "run": run_config,
        "first_trade": trades["entry_time"].min().isoformat() if len(trades) else None,
        "last_trade": trades["entry_time"].max().isoformat() if len(trades) else None,
        "splits": splits,
        "gate_a_on_unseen": gate_a(unseen, splits["unseen_2016_01_to_2021_10"]),
        "gate_a_on_full": gate_a(trades, splits["full"]),
        "per_year": per_year(trades),
        "signal_gate_counts": dict(gate_counts),
        "chunks": [
            {k: meta.get(k) for k in ("plan", "trades", "elapsed_s", "primary_bars")}
            for meta in chunk_metas
        ],
        "chunk_syncs": syncs,
        "notes": [
            "R = profit / money at risk at the stop, after costs; PF = sum of winning R / "
            "sum of losing R (equals $ PF under exact fixed-risk sizing).",
            "Trades are assigned to years and splits by ENTRY time.",
            "max_drawdown_R is peak-to-trough of cumulative R by exit time; the % figure "
            "compounds 0.25% risk per trade.",
            "engine_pnl/engine_lots in trades.csv restart at a 3,000 balance in every chunk "
            "and are not used for any metric.",
            "Gate A: >= 100 trades, PF >= 1.2 after costs, and not_one_year = the net R of "
            "every year except the best one is still > 0. Evaluated on the unseen split.",
            "Bootstrap: percentile interval of PF over 'resamples' iid resamples of the trade "
            "list (fixed seed); it ignores serial correlation between trades.",
            "carry_trade applies today's swap to every year (as its reference does); "
            "price_only shows the result without any swap income.",
        ],
    }


# ---------------------------------------------------------------------------
# CLI plumbing
# ---------------------------------------------------------------------------


def run_dir(run_name: str) -> Path:
    return output_dir(run_name)


def _git_head() -> str | None:
    try:
        return (
            subprocess.run(
                ["git", "rev-parse", "HEAD"],
                cwd=BACKEND_DIR,
                capture_output=True,
                text=True,
                timeout=20,
            ).stdout.strip()
            or None
        )
    except (OSError, subprocess.SubprocessError):
        return None


def parse_chunk_selection(text: str | None, count: int) -> list[int]:
    if not text:
        return list(range(count))
    chosen: set[int] = set()
    for part in text.split(","):
        if "-" in part:
            lo, hi = part.split("-", 1)
            chosen.update(range(int(lo), int(hi) + 1))
        else:
            chosen.add(int(part))
    return sorted(i for i in chosen if 0 <= i < count)


def resolve_symbol(spec: StrategySpec, symbol: str | None) -> tuple[str, bool]:
    symbol = (symbol or spec.default_symbol).upper()
    if symbol not in VERIFIED_SYMBOLS:
        raise SystemExit(f"{symbol} is not a verified Dukascopy symbol {VERIFIED_SYMBOLS}")
    if symbol not in DEFAULT_COSTS:
        raise SystemExit(f"no default costs for {symbol}")
    return symbol, STRATEGY_SCHEDULES[spec.name].supports_symbol(symbol)


def cmd_run(args) -> int:
    spec = SPECS[args.strategy]
    symbol, live_symbol = resolve_symbol(spec, args.symbol)
    start = to_utc_timestamp(args.start)
    end = to_utc_timestamp(args.end)
    chunk_months = spec.default_chunk_months if args.chunk_months is None else args.chunk_months
    if args.overlap_days is not None:
        spec = StrategySpec(**{**asdict(spec), "overlap_days": args.overlap_days})
    plans = plan_chunks(spec, start, end, chunk_months)
    folder = run_dir(args.run_name)
    chunks_dir = folder / "chunks"
    chunks_dir.mkdir(exist_ok=True)
    config_path = folder / "run_config.json"

    reference_args = list(spec.reference_args) + (
        args.reference_args.split() if args.reference_args else []
    )
    gates = args.gates if spec.kind == "engine" else "reference (precision path)"
    context_join = args.context_join if spec.kind == "precision" else "reference adapter"
    if config_path.exists() and not args.fresh:
        # Resuming (e.g. --only-chunks in several commands): the stored plan
        # and costs win; refuse if the command describes a different run.
        run_config = json.loads(config_path.read_text(encoding="utf-8"))
        keys = (
            "strategy",
            "symbol",
            "start",
            "end",
            "chunk_months",
            "gates",
            "reference_args",
            "context_join",
        )
        same = tuple(run_config[key] for key in keys) + (run_config["costs"]["spread_model"],)
        want = (
            spec.name,
            symbol,
            start.isoformat(),
            end.isoformat(),
            chunk_months,
            gates,
            reference_args,
            context_join,
            args.spread_model,
        )
        if same != want:
            raise SystemExit(
                f"{config_path} describes a different run {same}; use --fresh or a new --run-name"
            )
        plans = [ChunkPlan.from_json(plan) for plan in run_config["chunk_plans"]]
    else:
        costs = resolve_costs(
            symbol,
            spread_model=args.spread_model,
            spread_pips=args.spread_pips,
            slippage_pips=args.slippage_pips,
            use_mt5=not args.no_mt5,
        )
        swaps = None
        if spec.name == "carry_trade":
            default_long, default_short = CARRY_SWAP_POINTS.get(symbol, (None, None))
            swaps = (
                default_long if args.swap_long is None else args.swap_long,
                default_short if args.swap_short is None else args.swap_short,
            )
            if None in swaps:
                raise SystemExit(f"pass --swap-long and --swap-short (raw MT5 points) for {symbol}")
        run_config = {
            "run_name": args.run_name,
            "strategy": spec.name,
            "kind": spec.kind,
            "symbol": symbol,
            "symbol_in_live_schedule": live_symbol,
            "primary_tf": spec.primary_tf,
            "context_tf": spec.context_tf,
            "start": start.isoformat(),
            "end": end.isoformat(),
            "chunk_months": chunk_months,
            "overlap_days": spec.overlap_days,
            "state_life_days": spec.state_life_days,
            "pad_days": spec.pad_days,
            "gates": gates,
            "reference_args": reference_args,
            "context_join": context_join,
            "costs": asdict(costs) | {"engine_spread_pips": costs.engine_spread_pips},
            "swap_points": swaps,
            "server_timezone": "Europe/Athens",
            "data": "Dukascopy BID M1 via app.services.dukascopy_history.load_bars",
            "git_head": _git_head(),
            "python": platform.python_version(),
            "pandas": pd.__version__,
            "numpy": np.__version__,
            "chunk_plans": [plan.to_json() for plan in plans],
        }
        config_path.write_text(json.dumps(run_config, indent=2), encoding="utf-8")

    selected = parse_chunk_selection(args.only_chunks, len(plans))
    todo = [
        plans[i]
        for i in selected
        if args.rerun or not (chunks_dir / f"chunk_{plans[i].index:03d}.json").exists()
    ]
    print(
        f"{spec.name} {symbol} {start:%Y-%m-%d} -> {end:%Y-%m-%d}: {len(plans)} chunk(s), "
        f"running {len(todo)} with {args.workers} worker(s)",
        flush=True,
    )

    def launch(plan: ChunkPlan) -> tuple[int, int, float]:
        command = [
            sys.executable,
            str(Path(__file__).resolve()),
            "chunk",
            "--run-name",
            args.run_name,
            "--chunk-index",
            str(plan.index),
        ]
        t0 = time.perf_counter()
        log_path = chunks_dir / f"chunk_{plan.index:03d}.log"
        with open(log_path, "w", encoding="utf-8") as log:
            code = subprocess.run(
                command, cwd=BACKEND_DIR, stdout=log, stderr=subprocess.STDOUT
            ).returncode
        elapsed = time.perf_counter() - t0
        print(
            f"  chunk {plan.index:3d} {plan.own_start:%Y-%m-%d} -> {plan.entry_end:%Y-%m-%d}: "
            f"exit {code} in {elapsed:.0f}s",
            flush=True,
        )
        return plan.index, code, elapsed

    wall = time.perf_counter()
    if len(todo) == 1 or args.workers <= 1:
        results = [launch(plan) for plan in todo]
    else:
        with ThreadPoolExecutor(max_workers=min(args.workers, 8)) as pool:
            results = list(pool.map(launch, todo))
    failed = [index for index, code, _ in results if code != 0]
    print(f"wall time {time.perf_counter() - wall:.0f}s", flush=True)
    if failed:
        print(f"FAILED chunks {failed}; see {chunks_dir}/chunk_NNN.log", flush=True)
        return 1
    done = [p for p in plans if (chunks_dir / f"chunk_{p.index:03d}.json").exists()]
    if len(done) < len(plans):
        print(f"{len(done)}/{len(plans)} chunks done; run the rest (--only-chunks) then `merge`.")
        return 0
    return merge_and_report(args.run_name, resamples=args.bootstrap, seed=args.seed)


def cmd_chunk(args) -> int:
    folder = run_dir(args.run_name)
    run_config = json.loads((folder / "run_config.json").read_text(encoding="utf-8"))
    spec = SPECS[run_config["strategy"]]
    spec = StrategySpec(**{**asdict(spec), "overlap_days": run_config["overlap_days"]})
    plan = ChunkPlan.from_json(run_config["chunk_plans"][args.chunk_index])
    costs_fields = {k: v for k, v in run_config["costs"].items() if k in Costs.__dataclass_fields__}
    costs = Costs(**costs_fields)
    trades, meta = run_chunk(
        spec,
        run_config["symbol"],
        plan,
        costs,
        gates=run_config["gates"],
        reference_args=list(run_config["reference_args"]),
        swaps=tuple(run_config["swap_points"]) if run_config["swap_points"] else None,
        context_join=run_config["context_join"],
    )
    chunks_dir = folder / "chunks"
    trades.to_csv(chunks_dir / f"chunk_{plan.index:03d}.csv", index=False)
    (chunks_dir / f"chunk_{plan.index:03d}.json").write_text(
        json.dumps(meta, indent=2, default=str), encoding="utf-8"
    )
    print(
        json.dumps({"chunk": plan.index, "trades": meta["trades"], "elapsed_s": meta["elapsed_s"]})
    )
    return 0


def read_trades(path: Path) -> pd.DataFrame:
    frame = pd.read_csv(path)
    if len(frame) == 0:
        return empty_trades()
    for column in ("entry_time", "exit_time"):
        frame[column] = pd.to_datetime(frame[column], utc=True)
    return frame


def merge_and_report(run_name: str, *, resamples: int, seed: int) -> int:
    folder = run_dir(run_name)
    run_config = json.loads((folder / "run_config.json").read_text(encoding="utf-8"))
    spec = SPECS[run_config["strategy"]]
    spec = StrategySpec(**{**asdict(spec), "overlap_days": run_config["overlap_days"]})
    plans = [ChunkPlan.from_json(p) for p in run_config["chunk_plans"]]
    results = []
    for plan in plans:
        stem = folder / "chunks" / f"chunk_{plan.index:03d}"
        if not stem.with_suffix(".json").exists():
            raise SystemExit(f"chunk {plan.index} has not run yet")
        meta = json.loads(stem.with_suffix(".json").read_text(encoding="utf-8"))
        results.append((plan, read_trades(stem.with_suffix(".csv")), meta))
    merged, syncs = merge_chunks(spec, results)
    merged.insert(0, "symbol", run_config["symbol"])
    merged.insert(0, "strategy", run_config["strategy"])
    merged["split"] = split_of(merged["entry_time"])
    merged["year"] = merged["entry_time"].dt.year
    merged.to_csv(folder / "trades.csv", index=False)
    summary = summarize(
        merged, run_config, [r[2] for r in results], syncs, resamples=resamples, seed=seed
    )
    (folder / "summary.json").write_text(
        json.dumps(summary, indent=2, default=str), encoding="utf-8"
    )
    print_summary(summary, folder)
    return 0


def print_summary(summary: dict, folder: Path) -> None:
    run = summary["run"]
    print(
        f"\n=== {run['strategy']} {run['symbol']} {run['start'][:10]} -> {run['end'][:10]} "
        f"gates={run['gates']} spread_model={run['costs']['spread_model']} ==="
    )
    for name, stats in summary["splits"].items():
        if not stats.get("trades"):
            print(f"{name:28s} 0 trades")
            continue
        boot = stats.get("bootstrap") or {}
        print(
            f"{name:28s} {stats['trades']:5d} trades  WR {stats['win_rate'] * 100:5.1f}%  "
            f"PF {stats['profit_factor']}  exp {stats['expectancy_R']:+.3f}R  "
            f"net {stats['net_R']:+.1f}R  maxDD {stats['max_drawdown_R']:.1f}R  "
            f"PF95% [{boot.get('pf_ci95_low')}, {boot.get('pf_ci95_high')}]"
        )
    print("\nyear  trades   WR%     PF        expR    netR   split")
    for row in summary["per_year"]:
        pf = row["profit_factor"]
        pf_text = pf if isinstance(pf, str) or pf is None else f"{pf:.3f}"
        print(
            f"{row['year']}  {row['trades']:6d}  {row['win_rate'] * 100:5.1f}  {pf_text!s:>8}  "
            f"{row['expectancy_R']:+.3f}  {row['net_R']:+7.1f}  {row['split']}"
        )
    gate = summary["gate_a_on_unseen"]
    verdict = "PASS" if gate["pass"] else "FAIL"
    print(f"\nGate A on unseen: {verdict} {json.dumps(gate['checks'], default=str)}")
    print(f"written: {folder / 'trades.csv'}, {folder / 'summary.json'}")


def cmd_merge(args) -> int:
    return merge_and_report(args.run_name, resamples=args.bootstrap, seed=args.seed)


def cmd_report(args) -> int:
    folder = run_dir(args.run_name)
    run_config = json.loads((folder / "run_config.json").read_text(encoding="utf-8"))
    trades = read_trades(folder / "trades.csv")
    metas = []
    for path in sorted((folder / "chunks").glob("chunk_*.json")):
        metas.append(json.loads(path.read_text(encoding="utf-8")))
    summary = summarize(trades, run_config, metas, [], resamples=args.bootstrap, seed=args.seed)
    (folder / "summary.json").write_text(
        json.dumps(summary, indent=2, default=str), encoding="utf-8"
    )
    print_summary(summary, folder)
    return 0


def cmd_compare(args) -> int:
    a = read_trades(run_dir(args.a) / "trades.csv")
    b = read_trades(run_dir(args.b) / "trades.csv")
    keys_a, keys_b = set(_keys(a)), set(_keys(b))
    print(
        f"{args.a}: {len(a)} trades | {args.b}: {len(b)} trades | "
        f"identical {len(keys_a & keys_b)} | only in a {len(keys_a - keys_b)} | "
        f"only in b {len(keys_b - keys_a)}"
    )
    for key in sorted(keys_a ^ keys_b)[:20]:
        print("  diff:", "a" if key in keys_a else "b", key)
    r_a, r_b = a["R"].to_numpy(), b["R"].to_numpy()
    if len(a) == len(b) and keys_a == keys_b:
        print(f"max |R_a - R_b| = {np.abs(np.sort(r_a) - np.sort(r_b)).max() if len(a) else 0.0}")
    return 0 if keys_a == keys_b else 1


def cmd_equivalence(args) -> int:
    """Decision-by-decision: reference Gold1MTFBacktest vs FastGold1MTFBacktest."""
    spec = SPECS[args.strategy]
    if spec.name not in ("gold_1", "gold_2_zero_reversal"):
        raise SystemExit("equivalence applies to the gold adapters")
    start, end = to_utc_timestamp(args.start), to_utc_timestamp(args.end)
    strategy_cls, strategy_kwargs, _ = gold_ref.strategy_options(
        ["gold"] + list(spec.reference_args)
    )
    m1 = get_frame("XAUUSD", "M1", start, end, warmup_bars=gold_ref.M1_TAIL_WINDOW + 100)
    h4 = get_frame("XAUUSD", "H4", CONTEXT_FROM, end)
    reference = gold_ref.Gold1MTFBacktest(h4, strategy_cls=strategy_cls, **strategy_kwargs)
    fast = FastGold1MTFBacktest(h4, strategy_cls=strategy_cls, **strategy_kwargs).bind_primary(m1)
    first = int(m1.index.searchsorted(start))
    compared = signals = mismatches = 0
    t_ref = t_fast = 0.0
    for i in range(max(first, reference.min_bars_required - 1), len(m1)):
        window = m1.iloc[: i + 1]
        clear_indicator_cache()
        t0 = time.perf_counter()
        a = reference.generate_signal(window, "XAUUSD")
        t_ref += time.perf_counter() - t0
        clear_indicator_cache()
        t0 = time.perf_counter()
        b = fast.generate_signal(window, "XAUUSD")
        t_fast += time.perf_counter() - t0
        compared += 1
        same = (a is None and b is None) or (
            a is not None
            and b is not None
            and (a.direction, a.entry_price, a.stop_loss, a.take_profit, a.setup_reason, a.meta)
            == (b.direction, b.entry_price, b.stop_loss, b.take_profit, b.setup_reason, b.meta)
        )
        signals += a is not None
        if not same:
            mismatches += 1
            print("MISMATCH at", window.index[-1], a, b)
    result = {
        "strategy": spec.name,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "bars_compared": compared,
        "reference_signals": signals,
        "mismatches": mismatches,
        "zone_touch_state_equal": reference.base._zone_touch_counts == fast.base._zone_touch_counts,
        "reference_ms_per_bar": round(t_ref / max(compared, 1) * 1000, 3),
        "fast_ms_per_bar": round(t_fast / max(compared, 1) * 1000, 3),
    }
    print(json.dumps(result, indent=2))
    if args.run_name:
        (run_dir(args.run_name) / "equivalence.json").write_text(
            json.dumps(result, indent=2), encoding="utf-8"
        )
    return 0 if mismatches == 0 and result["zone_touch_state_equal"] else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="run (some) chunks in parallel, then merge and report")
    run.add_argument("--strategy", required=True, choices=sorted(SPECS))
    run.add_argument("--symbol")
    run.add_argument("--run-name", required=True)
    run.add_argument("--start", default=DATASET_START.isoformat())
    run.add_argument("--end", default=DEFAULT_END.isoformat())
    run.add_argument("--chunk-months", type=int, help="0 = one chunk; default per strategy")
    run.add_argument("--overlap-days", type=int)
    run.add_argument("--only-chunks", help="e.g. 0-7 or 8,9,10")
    run.add_argument("--workers", type=int, default=8)
    run.add_argument("--rerun", action="store_true", help="rerun chunks that already finished")
    run.add_argument("--fresh", action="store_true", help="overwrite an existing run_config.json")
    run.add_argument("--gates", choices=("live", "none"), default="live")
    run.add_argument("--spread-model", choices=("full", "half"), default="full")
    run.add_argument("--spread-pips", type=float)
    run.add_argument("--slippage-pips", type=float)
    run.add_argument("--no-mt5", action="store_true", help="skip the read-only symbol_info check")
    run.add_argument("--context-join", choices=precision_ref.CONTEXT_JOINS, default="closed")
    run.add_argument("--reference-args", help='extra reference flags, e.g. "--hit-and-run"')
    run.add_argument("--swap-long", type=float)
    run.add_argument("--swap-short", type=float)
    run.add_argument("--bootstrap", type=int, default=BOOTSTRAP_RESAMPLES)
    run.add_argument("--seed", type=int, default=BOOTSTRAP_SEED)
    run.set_defaults(func=cmd_run)

    chunk = sub.add_parser("chunk", help="(internal) run one chunk of a planned run")
    chunk.add_argument("--run-name", required=True)
    chunk.add_argument("--chunk-index", type=int, required=True)
    chunk.set_defaults(func=cmd_chunk)

    for name, func, text in (
        ("merge", cmd_merge, "merge finished chunks and report"),
        ("report", cmd_report, "recompute summary.json from trades.csv"),
    ):
        command = sub.add_parser(name, help=text)
        command.add_argument("--run-name", required=True)
        command.add_argument("--bootstrap", type=int, default=BOOTSTRAP_RESAMPLES)
        command.add_argument("--seed", type=int, default=BOOTSTRAP_SEED)
        command.set_defaults(func=func)

    compare = sub.add_parser("compare", help="diff two runs' trade lists")
    compare.add_argument("--a", required=True)
    compare.add_argument("--b", required=True)
    compare.set_defaults(func=cmd_compare)

    equivalence = sub.add_parser("equivalence", help="reference vs fast gold adapter, every bar")
    equivalence.add_argument(
        "--strategy", required=True, choices=("gold_1", "gold_2_zero_reversal")
    )
    equivalence.add_argument("--start", required=True)
    equivalence.add_argument("--end", required=True)
    equivalence.add_argument("--run-name")
    equivalence.set_defaults(func=cmd_equivalence)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args) or 0)


if __name__ == "__main__":
    raise SystemExit(main())
