"""Tests for scripts/validate_on_dukascopy.py: the pieces that must never
change a reference decision (fast gold adapter, live gates, chunk stitching,
context joins) and the reporting maths.

The reference scripts import MetaTrader5 at module level (they only ever
call it for MT5-sourced runs), so this module needs the package installed.
The one test that uses real Dukascopy history skips when it is absent.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("MetaTrader5")

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "scripts"))

import backtest_gold_1 as gold_ref  # noqa: E402
import backtest_precision_sl_tp as precision_ref  # noqa: E402
import validate_on_dukascopy as v  # noqa: E402

from ai_trading_engine.indicators.technical import clear_indicator_cache  # noqa: E402
from ai_trading_engine.strategies.base import Direction, Signal, Strategy  # noqa: E402

UTC = "UTC"


def ts(text: str) -> pd.Timestamp:
    return pd.Timestamp(text, tz=UTC)


# ---------------------------------------------------------------------------
# Live-gate constants must mirror the runner
# ---------------------------------------------------------------------------


def _runner_constant(name: str):
    tree = ast.parse(
        (BACKEND / "scripts" / "ai_demo_learning_runner.py").read_text(encoding="utf-8")
    )
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == name for target in node.targets
        ):
            return ast.literal_eval(node.value)
    raise AssertionError(f"{name} not found in the runner")


def test_live_gate_constants_match_the_runner():
    assert v.MIN_RISK_REWARD == _runner_constant("MIN_RISK_REWARD")
    assert v.STRATEGY_MIN_RISK_REWARD == _runner_constant("STRATEGY_MIN_RISK_REWARD")
    assert v.MAX_SPREAD_STOP_FRACTION == _runner_constant("MAX_SPREAD_STOP_FRACTION")
    assert precision_ref.MIN_RISK_REWARD == _runner_constant("MIN_RISK_REWARD")
    assert precision_ref.MAX_SPREAD_STOP_FRACTION == _runner_constant("MAX_SPREAD_STOP_FRACTION")


def test_strategy_specs_match_the_live_schedule():
    from app.services.ai_strategy_schedule import STRATEGY_SCHEDULES

    for name, spec in v.SPECS.items():
        schedule = STRATEGY_SCHEDULES[name]
        assert spec.primary_tf == schedule.primary_timeframe, name
        if spec.kind == "engine" and spec.context_tf:
            assert spec.context_tf in schedule.context_timeframes, name
        assert schedule.supports_symbol(spec.default_symbol) or spec.kind == "precision", name


def test_reference_args_build_the_approved_configurations():
    cls, kwargs, config = gold_ref.strategy_options(["x"] + list(v.SPECS["gold_1"].reference_args))
    assert cls is gold_ref.Gold1SupplyDemand and kwargs == {}
    assert "max_hold_bars" not in config and "early_exit_r_multiple" not in config

    cls, kwargs, config = gold_ref.strategy_options(
        ["x"] + list(v.SPECS["gold_2_zero_reversal"].reference_args)
    )
    assert cls is gold_ref.Gold2ZeroReversal and kwargs == {}
    assert "max_hold_bars" not in config  # the live runner has no time stop either

    _, _, hit_and_run = gold_ref.strategy_options(["x", "--zero-reversal", "--hit-and-run"])
    assert hit_and_run["max_hold_bars"] == 2 and hit_and_run["early_exit_r_multiple"] == 1.0

    import backtest_carry_trade as carry_ref

    kwargs, suffix = carry_ref.strategy_options(["x"] + list(v.SPECS["carry_trade"].reference_args))
    assert kwargs == {"stop_atr_mult": 4.5} and suffix == "_stop45"
    config = carry_ref.make_config("AUDJPY", 5.6, -12.8)
    assert (config.spread_pips, config.slippage_pips, config.pip_size) == (2.0, 0.5, 0.01)
    assert config.swap_pips_long == pytest.approx(0.56) and config.swap_pips_short == pytest.approx(
        -1.28
    )


# ---------------------------------------------------------------------------
# Fast gold adapter == reference adapter
# ---------------------------------------------------------------------------


def synthetic_ohlc(n: int, freq: str, seed: int, start: str = "2024-01-01") -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    index = pd.date_range(start, periods=n, freq=freq, tz=UTC, name="timestamp")
    steps = rng.normal(0, 4.0, n)
    steps[rng.random(n) < 0.08] *= 6  # impulsive bars, so zones exist
    close = 2_000 + np.cumsum(steps)
    open_ = np.concatenate(([close[0]], close[:-1]))
    high = np.maximum(open_, close) + rng.exponential(1.5, n)
    low = np.minimum(open_, close) - rng.exponential(1.5, n)
    return pd.DataFrame({"open": open_, "high": high, "low": low, "close": close}, index=index)


@pytest.mark.parametrize("strategy_cls", [gold_ref.Gold1SupplyDemand, gold_ref.Gold2ZeroReversal])
def test_structure_cache_returns_what_the_strategy_computes(strategy_cls):
    h4 = synthetic_ohlc(400, "4h", seed=3)
    fast = v.FastGold1MTFBacktest(h4, strategy_cls=strategy_cls)
    plain = strategy_cls()
    seen_trends, seen_zones = set(), 0

    for length in range(60, len(h4) + 1):
        prefix = h4.iloc[:length]
        clear_indicator_cache()
        trend = fast.base._h4_trend(prefix)
        assert trend == plain._h4_trend(prefix)
        assert fast.base._h4_trend(prefix) == trend  # served from the cache
        seen_trends.add(trend)
        for direction in ("up", "down"):
            clear_indicator_cache()
            zone = fast.base._find_zone(prefix, direction)
            assert zone == plain._find_zone(prefix, direction)
            seen_zones += zone is not None

    assert {"up", "down"} <= seen_trends and seen_zones > 0  # the data exercised both paths
    assert len(fast._trend_cache) == len(h4) - 59


def test_structure_cache_ignores_frames_that_are_not_a_prefix():
    h4 = synthetic_ohlc(200, "4h", seed=4)
    fast = v.FastGold1MTFBacktest(h4)
    shifted = h4.iloc[5:150]
    clear_indicator_cache()
    assert fast.base._h4_trend(shifted) == gold_ref.Gold1SupplyDemand()._h4_trend(shifted)
    assert fast._trend_cache == {}


def test_fast_validate_data_matches_the_full_window_check():
    m1 = synthetic_ohlc(1_000, "1min", seed=5)
    m1.iloc[700, m1.columns.get_loc("close")] = np.nan
    fast = v.FastGold1MTFBacktest(synthetic_ohlc(100, "4h", seed=6)).bind_primary(m1)
    reference = gold_ref.Gold1MTFBacktest(synthetic_ohlc(100, "4h", seed=6))

    for end in list(range(1, 80)) + list(range(650, 760)) + [999, 1_000]:
        window = m1.iloc[:end]
        assert fast.validate_data(window) == reference.validate_data(window), end
        tail = window.tail(gold_ref.M1_TAIL_WINDOW)
        assert fast.base.validate_data(tail) == gold_ref.Gold1SupplyDemand().validate_data(tail), (
            end
        )
    later = synthetic_ohlc(300, "1min", seed=7, start="2025-01-01")  # outside the bound frame
    assert fast._primary_nan.slice_bounds(later) is None
    assert fast.validate_data(later) == reference.validate_data(later)
    lookalike = synthetic_ohlc(800, "1min", seed=7)  # same timestamps, other prices
    lookalike.iloc[100, lookalike.columns.get_loc("open")] = np.nan
    assert fast._primary_nan.slice_bounds(lookalike.iloc[100:800]) is None
    assert fast.validate_data(lookalike.iloc[100:800]) is False  # its own NaN, not m1's


def _dukascopy_xauusd_available() -> bool:
    try:
        from app.services.dukascopy_history import HistoryStore, compiled_is_current

        return compiled_is_current(HistoryStore.at(), "XAUUSD", "BID", 2025)
    except Exception:
        return False


@pytest.mark.skipif(not _dukascopy_xauusd_available(), reason="Dukascopy XAUUSD 2025 not on disk")
@pytest.mark.parametrize("name", ["gold_1", "gold_2_zero_reversal"])
def test_fast_adapter_takes_every_real_decision_the_reference_takes(name):
    """2025-03-12 08:00-16:00 holds five real signals for each gold strategy."""
    start, end = ts("2025-03-12 08:00"), ts("2025-03-12 16:00")
    strategy_cls, kwargs, _ = gold_ref.strategy_options(["x"] + list(v.SPECS[name].reference_args))
    m1 = v.get_frame("XAUUSD", "M1", start, end, warmup_bars=gold_ref.M1_TAIL_WINDOW + 100)
    h4 = v.get_frame("XAUUSD", "H4", v.CONTEXT_FROM, end)
    reference = gold_ref.Gold1MTFBacktest(h4, strategy_cls=strategy_cls, **kwargs)
    fast = v.FastGold1MTFBacktest(h4, strategy_cls=strategy_cls, **kwargs).bind_primary(m1)

    signals = 0
    for i in range(int(m1.index.searchsorted(start)), len(m1)):
        window = m1.iloc[: i + 1]
        clear_indicator_cache()
        a = reference.generate_signal(window, "XAUUSD")
        clear_indicator_cache()
        b = fast.generate_signal(window, "XAUUSD")
        assert (a is None) == (b is None), window.index[-1]
        if a is not None:
            signals += 1
            assert (a.direction, a.entry_price, a.stop_loss, a.take_profit, a.meta) == (
                b.direction,
                b.entry_price,
                b.stop_loss,
                b.take_profit,
                b.meta,
            )
    assert signals == 5
    assert reference.base._zone_touch_counts == fast.base._zone_touch_counts


# ---------------------------------------------------------------------------
# Multi-timeframe joins: no lookahead
# ---------------------------------------------------------------------------


class _CaptureContext(gold_ref.Gold1SupplyDemand):
    seen: list = []

    def generate_signal_with_context(self, df, symbol, *, context_candles):
        _CaptureContext.seen.append((df.index[-1], context_candles["H4"].index[-1]))
        return None


def test_reference_gold_join_only_uses_h4_bars_closed_before_the_m1_bar():
    h4 = synthetic_ohlc(120, "4h", seed=8)
    m1 = synthetic_ohlc(
        60 + 600, "1min", seed=9, start=str(h4.index[80] - pd.Timedelta(minutes=60))
    )
    _CaptureContext.seen = []
    adapter = gold_ref.Gold1MTFBacktest(h4, strategy_cls=_CaptureContext)
    for i in range(60, len(m1)):
        adapter.generate_signal(m1.iloc[: i + 1], "XAUUSD")

    assert _CaptureContext.seen
    for m1_open, last_h4_open in _CaptureContext.seen:
        assert last_h4_open + pd.Timedelta(hours=4) <= m1_open  # closed before this M1 bar opened


@pytest.mark.parametrize(
    ("primary_tf", "context_tf"), [("M5", "H1"), ("M15", "H1"), ("M5", "M15"), ("H1", "H4")]
)
def test_closed_context_join_in_the_precision_path_has_no_lookahead(primary_tf, context_tf):
    p_min = precision_ref.MINUTES_PER_BAR[primary_tf]
    c_min = precision_ref.CONTEXT_MINUTES[context_tf]
    context_index = pd.date_range("2024-01-08", periods=200, freq=f"{c_min}min", tz=UTC)
    primary_opens = pd.date_range("2024-01-09", periods=200, freq=f"{p_min}min", tz=UTC)
    closed_shift = precision_ref.context_join_shift(primary_tf, context_tf, "closed")
    reference_shift = precision_ref.context_join_shift(primary_tf, context_tf, "reference")
    saw_forming_bar = False

    for primary_open in primary_opens:
        decision = primary_open + pd.Timedelta(minutes=p_min)  # the primary bar's close
        cutoff = int(context_index.searchsorted(primary_open + closed_shift, side="right"))
        used = context_index[:cutoff]
        assert (used + pd.Timedelta(minutes=c_min) <= decision).all()
        if cutoff < len(context_index):  # and nothing closed is left out
            assert context_index[cutoff] + pd.Timedelta(minutes=c_min) > decision
        ref_cutoff = int(context_index.searchsorted(primary_open + reference_shift, side="right"))
        saw_forming_bar |= bool(
            (context_index[:ref_cutoff] + pd.Timedelta(minutes=c_min) > decision).any()
        )
    if c_min > p_min:  # the reference join does hand out the forming bar - documented
        assert saw_forming_bar


# ---------------------------------------------------------------------------
# Wrappers
# ---------------------------------------------------------------------------


class _Fixed(Strategy):
    name = "fixed"
    min_bars_required = 1

    def __init__(self, signal):
        self.signal = signal

    def generate_signal(self, df, symbol):
        return self.signal


def _df(at: str = "2024-01-09 10:00") -> pd.DataFrame:
    return pd.DataFrame(
        {"open": [1.0], "high": [1.0], "low": [1.0], "close": [1.0]}, index=[ts(at)]
    )


def _signal(direction, entry, sl, tp) -> Signal:
    return Signal(direction, entry, sl, tp, "fixed", "test")


def test_live_gates_measure_rr_and_spread_from_the_live_fill():
    spread = 0.30
    # Sell fills at the bid (= entry): 1.30R passes gold_2's 1.25 floor.
    short = _signal(Direction.SHORT, 2000.0, 2003.0, 1996.1)
    gate = v.LiveGates(_Fixed(short), strategy_name="gold_2_zero_reversal", spread_price=spread)
    assert gate.generate_signal(_df(), "XAUUSD") is short
    # The same sell fails the default 1.50 floor of gold_1.
    gate = v.LiveGates(_Fixed(short), strategy_name="gold_1", spread_price=spread)
    assert gate.generate_signal(_df(), "XAUUSD") is None
    assert gate.counts["rejected_rr_floor"] == 1
    # A buy fills at the ask: 2.0R at the bid becomes (6 - 0.3) / (3 + 0.3) = 1.727R.
    long = _signal(Direction.LONG, 2000.0, 1997.0, 2006.0)
    gate = v.LiveGates(_Fixed(long), strategy_name="gold_1", spread_price=spread)
    assert gate.generate_signal(_df(), "XAUUSD") is long
    # Spread larger than 15% of the stop is refused.
    tight = _signal(Direction.SHORT, 2000.0, 2001.5, 1997.0)
    gate = v.LiveGates(_Fixed(tight), strategy_name="gold_1", spread_price=spread)
    assert gate.generate_signal(_df(), "XAUUSD") is None
    assert gate.counts["rejected_spread_vs_stop"] == 1
    # A buy whose ask is already through the target is refused on geometry.
    through = _signal(Direction.LONG, 2000.0, 1990.0, 2000.2)
    gate = v.LiveGates(_Fixed(through), strategy_name="gold_1", spread_price=spread)
    assert gate.generate_signal(_df(), "XAUUSD") is None
    assert gate.counts["rejected_geometry"] == 1


def test_live_gates_count_only_the_chunks_own_period():
    short = _signal(Direction.SHORT, 2000.0, 2001.0, 1990.0)
    gate = v.LiveGates(
        _Fixed(short), strategy_name="gold_1", spread_price=0.3, count_from=ts("2024-02-01")
    )
    gate.generate_signal(_df("2024-01-15"), "XAUUSD")
    assert sum(gate.counts.values()) == 0
    gate.generate_signal(_df("2024-02-02"), "XAUUSD")
    assert gate.counts["signals"] == 1


def test_entry_window_blocks_new_entries_from_its_end():
    short = _signal(Direction.SHORT, 2000.0, 2001.0, 1990.0)
    window = v.EntryWindow(_Fixed(short), ts("2024-02-01"))
    assert window.generate_signal(_df("2024-01-31 23:59"), "XAUUSD") is short
    assert window.generate_signal(_df("2024-02-01 00:00"), "XAUUSD") is None
    assert window.min_bars_required == 1 and window.name == "fixed"


# ---------------------------------------------------------------------------
# Costs and re-pricing
# ---------------------------------------------------------------------------


def test_default_costs_are_the_agreed_ones_in_price_terms():
    gold = v.resolve_costs(
        "XAUUSD", spread_model="full", spread_pips=None, slippage_pips=None, use_mt5=False
    )
    assert gold.spread_price == pytest.approx(0.30) and gold.slippage_price == pytest.approx(0.10)
    assert gold.engine_spread_pips == pytest.approx(6.0)  # engine charges half of what it is given
    for symbol, spread in {"EURUSD": 1.0, "GBPUSD": 1.4, "USDJPY": 1.2, "AUDJPY": 2.0}.items():
        costs = v.resolve_costs(
            symbol, spread_model="half", spread_pips=None, slippage_pips=None, use_mt5=False
        )
        assert costs.spread_pips == spread and costs.slippage_pips == 0.3
        assert costs.engine_spread_pips == spread


def test_mt5_spread_is_used_only_when_it_is_worse(monkeypatch):
    monkeypatch.setattr(v, "mt5_spread_pips", lambda symbol: {"spread_pips": 4.1})
    worse = v.resolve_costs(
        "XAUUSD", spread_model="full", spread_pips=None, slippage_pips=None, use_mt5=True
    )
    assert worse.spread_pips == 4.1
    monkeypatch.setattr(v, "mt5_spread_pips", lambda symbol: {"spread_pips": 2.1})
    better = v.resolve_costs(
        "XAUUSD", spread_model="full", spread_pips=None, slippage_pips=None, use_mt5=True
    )
    assert better.spread_pips == 3.0


def _precision_trade(direction, entry, sl, tp, reason):
    return {
        "entry_time": ts("2024-01-09 10:00"),
        "exit_time": ts("2024-01-09 12:00"),
        "direction": direction,
        "entry": entry,
        "stop_loss": sl,
        "take_profit": tp,
        "exit_reason": reason,
        "spread_price": 0.0001,
        "r_multiple": 2.0 if reason == "tp" else -1.0,
        "rr": 2.0,
        "minutes_to_exit": 120,
    }


def test_precision_trades_are_charged_the_other_half_spread_plus_slippage():
    costs = v.Costs("EURUSD", 1.0, 0.3, "full", 0.0001)
    # Reference long entry 1.10005 = close 1.10000 + half spread; fill moves 0.5 + 0.3 pip more.
    win = v.reprice_precision_trade(
        _precision_trade("long", 1.10005, 1.09905, 1.10205, "tp"), costs
    )
    fill = 1.10005 + 0.00008
    assert win["entry_price"] == pytest.approx(fill)
    assert win["R"] == pytest.approx((1.10205 - fill) / (fill - 1.09905))
    loss = v.reprice_precision_trade(
        _precision_trade("short", 1.09995, 1.10095, 1.09795, "sl"), costs
    )
    assert loss["R"] == pytest.approx(-1.0)  # a stop-out is still exactly -1R from the fill
    assert loss["risk_distance"] == pytest.approx(0.001 + 0.00008)
    half = v.reprice_precision_trade(
        _precision_trade("long", 1.10005, 1.09905, 1.10205, "tp"),
        v.Costs("EURUSD", 1.0, 0.3, "half", 0.0001),
    )
    assert half["entry_price"] == pytest.approx(1.10005 + 0.00003)


def test_engine_trades_are_converted_to_r_from_money_at_risk():
    config = v.BacktestConfig(pip_size=0.01, pip_value_per_lot=10.0)
    trades = pd.DataFrame(
        {
            "entry_time": [ts("2024-01-09 10:00"), ts("2024-01-12 10:00")],
            "exit_time": [ts("2024-01-11 10:00"), ts("2024-01-15 10:00")],
            "direction": ["long", "long"],
            "entry_price": [100.0, 100.0],
            "stop_loss": [99.0, 99.0],
            "take_profit": [102.0, 102.0],
            "exit_price": [102.0, 99.0],
            "exit_reason": ["take_profit", "stop_loss"],
            "risk_distance": [1.0, 1.0],
            "lots": [0.02, 0.05],
            "pnl": [40.0 + 1.0, -50.0 + 2.5],
            "swap_accrued": [1.0, 2.5],
            "setup_reason": ["a", "b"],
        }
    ).set_index("entry_time")
    out = v.engine_trades_frame(trades, config)
    # risk money = 100 pips * $10 * lots
    assert out["R"].tolist() == pytest.approx([41.0 / 20.0, -47.5 / 50.0])
    assert out["swap_R"].tolist() == pytest.approx([0.05, 0.05])
    assert out["price_R"].tolist() == pytest.approx([2.0, -1.0])


# ---------------------------------------------------------------------------
# Chunk plans and stitching
# ---------------------------------------------------------------------------


def test_chunk_plan_overlaps_pads_and_covers_the_range():
    spec = v.SPECS["gold_1"]
    plans = v.plan_chunks(spec, ts("2016-01-01"), ts("2018-07-01"), 12)
    assert [p.own_start for p in plans] == [ts("2016-01-01"), ts("2017-01-01"), ts("2018-01-01")]
    assert [p.entry_end for p in plans] == [ts("2017-01-01"), ts("2018-01-01"), ts("2018-07-01")]
    assert plans[0].trade_start == plans[0].own_start
    assert plans[1].trade_start == ts("2017-01-01") - pd.Timedelta(days=spec.overlap_days)
    assert plans[1].data_end == ts("2018-01-01") + pd.Timedelta(days=spec.pad_days)
    assert plans[-1].is_last and plans[-1].data_end == ts("2018-07-01")
    assert len(v.plan_chunks(spec, ts("2016-01-01"), ts("2018-07-01"), 0)) == 1


def trades_frame(rows) -> pd.DataFrame:
    frame = pd.DataFrame(
        [
            {
                "entry_time": ts(entry),
                "exit_time": ts(exit_),
                "direction": "short",
                "entry_price": price,
                "stop_loss": price + 1,
                "take_profit": price - 2,
                "exit_price": price - 2,
                "exit_reason": "take_profit",
                "R": r,
            }
            for entry, exit_, price, r in rows
        ]
    )
    return frame if len(frame) else v.empty_trades()


def _plan(index=1, trade_start="2024-01-01", own_start="2024-02-01", entry_end="2024-03-01"):
    return v.ChunkPlan(index, ts(own_start), ts(trade_start), ts(entry_end), ts(entry_end), True)


def test_stitch_hands_over_where_both_runs_agree():
    truth = trades_frame(
        [
            ("2024-01-05", "2024-01-06", 10, 1),
            ("2024-01-20", "2024-01-22", 11, 1),
            ("2024-01-28", "2024-01-29", 12, 1),
        ]
    )
    chunk = trades_frame(
        [
            ("2024-01-03", "2024-01-08", 9, -1),  # warm-up disagreement before the sync point
            ("2024-01-20", "2024-01-22", 11, 1),
            ("2024-01-28", "2024-01-29", 12, 1),
            ("2024-02-10", "2024-02-11", 13, 1),
        ]
    )
    merged, info = v.stitch(truth, chunk, _plan(), pd.Timedelta(0))
    assert merged["entry_price"].tolist() == [10, 11, 12, 13]
    assert info["matched_overlap_trades"] == 2


def test_stitch_requires_state_lifetime_agreement_before_the_handover():
    truth = trades_frame([("2024-01-12", "2024-01-13", 11, 1), ("2024-01-28", "2024-01-29", 12, 1)])
    chunk = trades_frame(
        [("2024-01-14", "2024-01-15", 99, -1), ("2024-01-28", "2024-01-29", 12, 1)]
    )
    merged, info = v.stitch(truth, chunk, _plan(), pd.Timedelta(days=5))
    # Jan 11-15 is ruled out (the runs disagree inside the 5-day state window);
    # the first agreeing hand-over is the shared Jan 28 entry.
    assert info["sync_time"] == ts("2024-01-28").isoformat()
    assert merged["entry_price"].tolist() == [11, 12]


def test_stitch_takes_a_later_common_flat_point_for_stateless_strategies():
    truth = trades_frame([("2024-01-25", "2024-01-26", 11, 1)])
    chunk = trades_frame([("2024-01-25", "2024-01-26", 99, -1)])
    merged, info = v.stitch(truth, chunk, _plan(), pd.Timedelta(0))
    assert info["sync_time"] == ts("2024-01-26").isoformat()  # both flat, nothing after
    assert merged["entry_price"].tolist() == [11]


def test_stitch_refuses_a_boundary_that_never_syncs():
    # The truth holds one position across the whole overlap and past the
    # boundary; the chunk holds a different one: no common flat point.
    truth = trades_frame([("2023-12-20", "2024-02-15", 11, 1)])
    chunk = trades_frame([("2024-01-01 01:00", "2024-02-10", 99, -1)])
    with pytest.raises(v.ChunkSyncError):
        v.stitch(truth, chunk, _plan(), pd.Timedelta(0))


def test_flat_follows_the_engines_exit_then_entry_order():
    trades = trades_frame([("2024-01-05 10:00", "2024-01-05 12:00", 10, 1)])
    assert v._flat(trades, ts("2024-01-05 10:00"))  # the entry decision itself
    assert not v._flat(trades, ts("2024-01-05 11:00"))
    assert v._flat(trades, ts("2024-01-05 12:00"))  # exit processed before the next entry


# ---------------------------------------------------------------------------
# Reporting maths
# ---------------------------------------------------------------------------


def r_trades(entries_and_r) -> pd.DataFrame:
    rows = []
    for entry, r in entries_and_r:
        start = ts(entry)
        rows.append(
            {
                "entry_time": start,
                "exit_time": start + pd.Timedelta(hours=5),
                "R": r,
                "exit_reason": "take_profit" if r > 0 else "stop_loss",
                "swap_R": 0.0,
                "price_R": r,
            }
        )
    return pd.DataFrame(rows)


def test_stats_profit_factor_expectancy_and_drawdown_in_r():
    trades = r_trades(
        [
            ("2020-01-01", 2.0),
            ("2020-01-02", -1.0),
            ("2020-01-03", -1.0),
            ("2020-01-04", 2.0),
            ("2020-01-05", -1.0),
        ]
    )
    stats = v.stats_for(trades)
    assert stats["trades"] == 5 and stats["wins"] == 2
    assert stats["profit_factor"] == pytest.approx(4.0 / 3.0)
    assert stats["expectancy_R"] == pytest.approx(0.2)
    assert stats["net_R"] == pytest.approx(1.0)
    assert stats["max_drawdown_R"] == pytest.approx(2.0)


def test_per_year_splits_2021_at_the_design_boundary_and_gate_a():
    trades = r_trades(
        [
            ("2019-03-01", -1.0),
            ("2020-03-01", 3.0),
            ("2021-10-31", 1.0),
            ("2021-11-01", -1.0),
            ("2022-01-05", 2.0),
        ]
    )
    rows = v.per_year(trades)
    assert [(row["year"], row["split"]) for row in rows] == [
        (2019, "unseen"),
        (2020, "unseen"),
        (2021, "unseen"),
        (2021, "design"),
        (2022, "design"),
    ]
    unseen = trades[trades["entry_time"] < v.DESIGN_START]
    gate = v.gate_a(unseen, v.stats_for(unseen))
    assert gate["checks"]["min_trades"]["pass"] is False
    assert gate["checks"]["profit_factor"]["pass"] is True
    assert gate["checks"]["not_one_year"]["best_year"] == 2020
    assert gate["checks"]["not_one_year"]["net_R_without_best_year"] == pytest.approx(0.0)
    assert (
        gate["checks"]["not_one_year"]["pass"] is False
    )  # 2019+2021 net zero: 2020 carried it all
    assert gate["pass"] is False


def test_bootstrap_interval_is_deterministic_and_survives_lossless_resamples():
    r = np.array([2.0, 2.0, 2.0, -1.0])
    first = v.bootstrap_pf(r, 2_000, seed=7)
    assert first == v.bootstrap_pf(r, 2_000, seed=7)
    assert first["pf_ci95_low"] <= first["pf_median"]
    assert first["share_resamples_without_losses"] > 0
    assert first["pf_ci95_high"] == "inf"  # reported as such, never NaN
    winners = v.bootstrap_pf(np.array([1.0, 1.0, 1.0]), 500, seed=1)
    assert winners["pf_ci95_low"] == "inf"
