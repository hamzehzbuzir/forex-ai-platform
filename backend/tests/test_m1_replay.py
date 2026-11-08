"""Unit tests for scripts/m1_replay.py on synthetic M1 bars (no history needed)."""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import m1_replay as R  # noqa: E402

SP, SL = 0.30, 0.10  # XAUUSD: 3.0 / 1.0 pips of 0.10
T0 = 1_700_000_020 - (1_700_000_020 % 60)
FLAT = [(100, 100.2, 99.8, 100)] * 5


def bars(rows):
    t = np.array([T0 + 60 * i for i in range(len(rows))], dtype=np.int64)
    a = np.array(rows, dtype=float)
    return (t, a[:, 0], a[:, 1], a[:, 2], a[:, 3])


def run(rows, side, otype, price, sl, tp, events=(), t_sl=None):
    return R.sim_unit("XAUUSD", side, otype, price, T0 - 30, sl, t_sl, tp, list(events), data=bars(rows))


def test_market_buy_pays_ask_and_hits_tp_on_bid():
    r = run(FLAT + [(100, 103.0, 99.9, 102.5)], "buy", "market", None, 95.0, 102.0)
    assert r["fill"] == pytest.approx(100 + SP + SL)
    assert r["exit_reason"] == "tp"
    assert r["pnl_price"] == pytest.approx(102.0 - (100 + SP + SL))


def test_long_stop_on_bid_pays_slippage_and_r():
    r = run(FLAT + [(100, 100.1, 94.0, 94.5)], "buy", "market", None, 95.0, 110.0)
    fill = 100 + SP + SL
    assert r["exit_reason"] == "sl"
    assert r["R"] == pytest.approx(((95.0 - SL) - fill) / (fill - 95.0))


def test_gap_through_stop_fills_at_open():
    r = run(FLAT + [(93.0, 93.5, 92.0, 93.0)], "buy", "market", None, 95.0, 110.0)
    assert r["pnl_price"] == pytest.approx((93.0 - SL) - (100 + SP + SL))


def test_same_bar_stop_and_target_assumes_stop():
    r = run(FLAT + [(100, 103.0, 94.0, 100)], "buy", "market", None, 95.0, 102.0)
    assert r["exit_reason"] == "sl"


def test_short_target_needs_the_ask():
    r = run(FLAT + [(100, 100.1, 97.8, 98)], "sell", "market", None, 105.0, 98.0)
    assert r["exit_reason"] != "tp"
    r = run(FLAT + [(100, 100.1, 97.6, 98)], "sell", "market", None, 105.0, 98.0)
    assert r["exit_reason"] == "tp"
    assert r["pnl_price"] == pytest.approx((100 - SL) - 98.0)


def test_short_stop_on_the_ask():
    r = run(FLAT + [(100, 104.8, 99.5, 100)], "sell", "market", None, 105.0, 90.0)
    assert r["exit_reason"] == "sl"
    assert r["pnl_price"] == pytest.approx((100 - SL) - (105.0 + SL))


def test_buy_limit_fills_on_ask_and_skips_tp_on_fill_bar():
    rows = FLAT + [(100, 100.1, 98.5, 99), (99, 101.5, 98.9, 101)]
    r = run(rows, "buy", "limit", 98.9, 95.0, 101.0)
    assert r["fill"] == pytest.approx(98.9)
    assert r["exit_reason"] == "tp"


def test_unreached_limit_is_not_filled():
    assert run(FLAT * 3, "buy", "limit", 90.0, 85.0, 95.0)["status"] == "not_filled"


def test_breakeven_moves_stop_to_fill():
    rows = FLAT + [(100, 101.0, 99.9, 101.0), (101, 101.1, 100.0, 100.2)]
    r = run(rows, "buy", "market", None, 95.0, 110.0, events=[(T0 + 60 * 5 + 10, "breakeven", None)])
    assert r["exit_reason"] == "moved_sl"
    assert r["pnl_price"] == pytest.approx(-SL)


def test_close_all_exits_at_next_open():
    rows = FLAT + [(100, 100.5, 99.9, 100.4), (100.4, 100.6, 100.3, 100.5)]
    r = run(rows, "buy", "market", None, 95.0, 110.0, events=[(T0 + 60 * 5 + 5, "close_all", None)])
    assert r["exit_reason"] == "close"
    assert r["pnl_price"] == pytest.approx((100.4 - SL) - (100 + SP + SL))


def test_partial_close_then_target():
    rows = FLAT + [(100, 100.5, 99.9, 100.4), (100.4, 103.0, 100.3, 102.5)]
    r = run(rows, "buy", "market", None, 95.0, 102.0, events=[(T0 + 60 * 5 + 5, "close_partial", None)])
    fill = 100 + SP + SL
    assert r["pnl_price"] == pytest.approx(0.5 * ((100.4 - SL) - fill) + 0.5 * (102.0 - fill))


def test_late_stop_applies_only_from_its_time():
    rows = FLAT + [(100, 100.1, 96.0, 96.5), (96.5, 96.6, 96.0, 96.2), (96.2, 96.3, 94.0, 94.5)]
    r = run(rows, "buy", "market", None, 95.0, 110.0, t_sl=T0 + 60 * 6 + 1)
    assert r["exit_reason"] == "sl"
    assert r["t_exit"] == T0 + 60 * 7


def test_cancel_before_reach_means_no_fill():
    rows = FLAT + [(100, 100.1, 99.5, 99.6)] * 3 + [(99.6, 99.7, 98.0, 98.5)]
    ev = [(T0 + 60 * 7, "cancel_pending", None)]
    assert run(rows, "buy", "limit", 98.9, 95.0, 101.0, events=ev)["status"] == "not_filled"
