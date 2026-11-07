"""C1 control for R2, pre-registered in research_strategies.py (2026-11-08).

Question: does R2's RSI(10) timing beat entering at random in the 200-day
trend direction?

The control keeps R2's stop, R2's holding periods, R2's costs, R2's trade
count and one position per symbol. Only the entry day changes: it is drawn
at random from the days that pass the trend filter (close vs SMA(200)).

Fills, the stop scan and exit prices mirror video_strategy_lab.simulate
exactly:
- entry at the next open (a buy at the ask);
- the long stop triggers on the bid low, the short stop on the ask high;
- stop exits pay slippage, and a gap through the stop fills at the M1 open;
- a time exit fills at the open after h bars.

Usage (from backend/):
  python scripts/r2_random_control.py --tag main
  python scripts/r2_random_control.py --symbols EURJPY,NZDUSD --tag holdout_pairs_1
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import video_strategy_lab as lab  # noqa: E402
from history_source import get_frame  # noqa: E402
from research_strategies import RSI10PullbackStop3  # noqa: E402
from video_strategies import atr, sma  # noqa: E402

SEED = 20261108
HMAX = 10  # R2's time exit: at most 10 bars


def candidate_outcomes(symbol: str, bars: pd.DataFrame, m1: pd.DataFrame) -> dict:
    """For every signal bar i that passes the trend filter, per direction:
    (entry bar e, period, R for h = 1..HMAX, first bar a new entry may use).

    The R values reproduce lab.simulate for the same entry, stop and a time
    exit at the open of bar e + h."""
    spread_pips, slip_pips = lab.COSTS[symbol]
    pip = lab.pip_size(symbol)
    spread, slip = spread_pips * pip, slip_pips * pip
    close = bars["close"]
    m200 = sma(close, 200).to_numpy()
    a20 = atr(bars, 20).to_numpy()
    cc = close.to_numpy()
    tf_open = bars["open"].to_numpy()
    idx = bars.index
    n = len(bars)
    first = max(int(idx.searchsorted(pd.Timestamp(lab.START, tz="UTC"))), 1)
    split_ts = pd.Timestamp(lab.SPLIT, tz="UTC")
    m_o = m1["open"].to_numpy()
    m_h = m1["high"].to_numpy()
    m_l = m1["low"].to_numpy()
    edges = np.append(m1.index.searchsorted(idx), len(m1))  # edges[j]: first M1 row of bar j
    out: dict[int, list] = {1: [], -1: []}
    for i in range(max(first, 200), n - 1 - HMAX):
        if not (np.isfinite(m200[i]) and np.isfinite(a20[i])):
            continue
        for d in (1, -1):
            if (d > 0 and not cc[i] > m200[i]) or (d < 0 and not cc[i] < m200[i]):
                continue
            e = i + 1
            fill = tf_open[e] + (spread + slip if d > 0 else -slip)
            stop = cc[i] - d * 3 * a20[i]
            risk = (fill - stop) if d > 0 else (stop + slip - fill)
            if not risk > 0:
                continue
            lo, hi = edges[e], edges[e + HMAX]
            hit = (m_l[lo:hi] <= stop) if d > 0 else ((m_h[lo:hi] + spread) >= stop)
            stop_bar = None
            if hit.any():
                k = int(np.argmax(hit))
                stop_bar = int(np.searchsorted(edges, lo + k, side="right") - 1)
                o = m_o[lo + k]
                stop_exit = (min(stop, o) - slip) if d > 0 else (max(stop, o + spread) + slip)
            rs = np.empty(HMAX)
            free = np.empty(HMAX, dtype=np.int64)
            for h in range(1, HMAX + 1):
                if stop_bar is not None and stop_bar <= e + h - 1:
                    px = stop_exit
                    free[h - 1] = stop_bar + 1  # the lab may signal at the stop bar's close
                else:
                    nxt = tf_open[e + h]
                    px = (nxt - slip) if d > 0 else (nxt + spread + slip)
                    free[h - 1] = e + h  # a signal at bar e+h-1's close may enter at e+h
                rs[h - 1] = (px - fill) * d / risk
            out[d].append((e, 0 if idx[e] < split_ts else 1, rs, free))
    return out


def pf_of(rs: list[float]) -> float:
    a = np.asarray(rs, dtype=float)
    gains, losses = a[a > 0].sum(), -a[a < 0].sum()
    return float(gains / losses) if losses > 0 else math.inf


def one_draw(rng, cands, need, holds, max_attempts=500):
    """Random trades for one symbol, matching R2's count per (period, direction),
    never overlapping (one position per symbol)."""
    tokens = [key for key, k in need.items() for _ in range(k)]
    rng.shuffle(tokens)
    pools = {
        (p, d): np.array([ci for ci, c in enumerate(cands[d]) if c[1] == p], dtype=np.int64)
        for p, d in need
    }
    taken: list[tuple[int, int]] = []
    res: list[tuple[int, float]] = []
    short = 0
    for p, d in tokens:
        pool = pools[(p, d)]
        if len(pool) == 0:
            short += 1
            continue
        for _ in range(max_attempts):
            e, _, rs, free = cands[d][pool[rng.integers(len(pool))]]
            h = int(holds[d][rng.integers(len(holds[d]))])
            f = int(free[h - 1])
            if any(e < f2 and e2 < f for e2, f2 in taken):
                continue
            taken.append((e, f))
            res.append((p, float(rs[h - 1])))
            break
        else:
            short += 1
    return res, short


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--symbols", default=",".join(lab.DEFAULT_SYMBOLS))
    ap.add_argument("--root", default=str(lab.DEFAULT_ROOT))
    ap.add_argument("--draws", type=int, default=1000)
    ap.add_argument("--start", default=lab.START)
    ap.add_argument("--split", default=lab.SPLIT)
    ap.add_argument("--end", default=lab.END)
    ap.add_argument("--tag", required=True)
    args = ap.parse_args(argv)
    lab._set_periods(args.start, args.split, args.end)
    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    root = Path(args.root)
    a_key, b_key = lab.period_labels()
    split = pd.Timestamp(lab.SPLIT)

    per_symbol: dict = {}
    r2_by_period: dict[int, list[float]] = {0: [], 1: []}
    holds: dict[int, list[int]] = {1: [], -1: []}
    for sym in symbols:
        strat = RSI10PullbackStop3()
        tf = get_frame(sym, strat.timeframe, lab.START, lab.END, warmup_bars=strat.warmup,
                       root=root, allow_unverified=True)
        m1 = get_frame(sym, "M1", lab.START, lab.END, root=root, allow_unverified=True)
        trades = lab.simulate(strat, sym, tf, m1)
        need: dict[tuple[int, int], int] = {}
        for t in trades:
            p = 0 if pd.Timestamp(t.entry_time) < split else 1
            need[(p, t.direction)] = need.get((p, t.direction), 0) + 1
            r2_by_period[p].append(t.r)
            if t.reason == "rule_exit":
                # lab.simulate counts the exit bar in bars_held for rule exits
                # (decision at bar j's close, exit at j+1's open -> j+1-e+1), so
                # the number of bars between entry and exit open is bars_held - 1.
                holds[t.direction].append(t.bars_held - 1)
        per_symbol[sym] = {"need": need, "cands": candidate_outcomes(sym, tf, m1)}
        print(f"  {sym}: R2 trades {len(trades)} need {need} candidates "
              f"long {len(per_symbol[sym]['cands'][1])} short {len(per_symbol[sym]['cands'][-1])}",
              flush=True)
        del m1

    fallback = holds[1] + holds[-1]
    for d in (1, -1):
        if not holds[d]:
            print(f"  no R2 rule exits for direction {d}; using both directions' holds", flush=True)
            holds[d] = fallback
    hold_arr = {d: np.asarray(v, dtype=np.int64) for d, v in holds.items()}

    rng = np.random.default_rng(SEED)
    pfs = {0: [], 1: []}
    nets = {0: [], 1: []}
    shortfall = 0
    for _ in range(args.draws):
        by_p: dict[int, list[float]] = {0: [], 1: []}
        for sym in symbols:
            res, short = one_draw(rng, per_symbol[sym]["cands"], per_symbol[sym]["need"], hold_arr)
            shortfall += short
            for p, r in res:
                by_p[p].append(r)
        for p in (0, 1):
            if by_p[p]:
                pfs[p].append(pf_of(by_p[p]))
                nets[p].append(float(np.sum(by_p[p])))

    report: dict = {
        "control": "C1 r2_trend_random_control",
        "seed": SEED,
        "draws": args.draws,
        "symbols": symbols,
        "periods": {a_key: [lab.START, lab.SPLIT], b_key: [lab.SPLIT, lab.END]},
        "hold_periods_used": {str(d): sorted(set(map(int, v))) for d, v in holds.items()},
        "draw_shortfall_trades": shortfall,
    }
    for p, key in ((0, a_key), (1, b_key)):
        r2 = r2_by_period[p]
        if not r2 or not pfs[p]:
            report[key] = {"r2_trades": len(r2), "note": "no trades in this period"}
            continue
        r2_pf, r2_net = pf_of(r2), float(np.sum(r2))
        c = np.asarray([x if math.isfinite(x) else 1e9 for x in pfs[p]])
        ge = int((c >= r2_pf).sum())
        report[key] = {
            "r2_trades": len(r2),
            "r2_pf": round(r2_pf, 4),
            "r2_net_r": round(r2_net, 2),
            "control_pf_median": round(float(np.median(c)), 4),
            "control_pf_p05": round(float(np.percentile(c, 5)), 4),
            "control_pf_p95": round(float(np.percentile(c, 95)), 4),
            "control_net_r_median": round(float(np.median(nets[p])), 2),
            "p_value": round((ge + 1) / (len(c) + 1), 4),
            "beats_control_p_lt_0_05": (ge + 1) / (len(c) + 1) < 0.05,
        }
        print(f"  {key}: {report[key]}", flush=True)
    verdict_keys = [k for k in (a_key, b_key) if "p_value" in report.get(k, {})]
    report["verdict"] = (
        "RSI timing beats random-in-trend in both periods (necessary, not sufficient)"
        if len(verdict_keys) == 2 and all(report[k]["beats_control_p_lt_0_05"] for k in verdict_keys)
        else "no evidence the RSI timing beats random entries in the trend direction"
    )
    print(f"  VERDICT: {report['verdict']}", flush=True)
    lab.OUT_DIR.mkdir(parents=True, exist_ok=True)
    (lab.OUT_DIR / f"c1_r2_trend_random_control__{args.tag}.json").write_text(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
