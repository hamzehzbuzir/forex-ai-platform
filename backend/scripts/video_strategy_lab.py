"""Backtest lab for strategies taken verbatim from public trading videos.

Why this exists: the owner asked to stop inventing strategies and test what
popular educators already teach (The Trading Channel, Rayner Teo). Each
strategy in scripts/video_strategies.py is a literal transcription of one
video's stated rules; nothing is tuned. This lab runs them on 10 years of
Dukascopy BID history with the same cost model and the same Gate A as
validate_on_dukascopy.py.

Execution model (deliberately conservative, all prices from BID bars):
- Signals are evaluated at the CLOSE of a strategy-timeframe bar and filled
  at the OPEN of the next bar. A buy fills at the ask (bid + spread), a sell
  at the bid; both pay slippage.
- Stops and targets are levels drawn on the (bid) chart, as the presenter
  draws them. A long's stop triggers on the bid; a short's stop and target
  trigger on the ask (bid + spread). Stop exits pay slippage; a gap through
  the stop fills at the bar open, not at the stop.
- Exits are resolved on M1 bars inside each strategy bar. When one M1 bar
  touches both stop and target, the stop is assumed (worst case).
- Indicator exits / trailing updates happen at strategy-bar closes and fill
  at the next bar open.
- One position per symbol at a time. Swap is NOT modelled (noted per
  strategy; it matters for multi-day holds).

Known biases, measured by the 2026-11-08 audit. The cost items make a result
look better than live trading would; the bar clock can move it either way:
- D1 fills land on the daily rollover minute (17:00 New York) or the weekly
  open. The real spread there is several times the constant one charged
  here: the BID steps down 0.9-4.3 pips in that minute on FX, and gold's
  reopen print sits about $0.53 below the next minute. Cost for R2: about
  0.02 R per trade.
- No swap. R2 held about 6 swap-nights per trade, costing about 0.01 R per
  trade. A carry strategy must model swap, because there it is the return.
- D1 bars are cut at Athens midnight. In the 3-4 weeks a year when US and
  EU daylight saving differ, this leaves a one-hour Sunday bar that
  indicators and time exits count as a full day. On New York close bars,
  R2's 2016-2021 PF moved from 1.90 to 1.66, so threshold strategies are
  sensitive to this. Across five clocks that MT5 brokers use (Athens, New
  York close, fixed UTC+2, UTC+3, UTC), R2's 2016-2021 PF ranged from 1.44
  to 2.09, and its holdout swung from -3.7 R to +3.2 R. A D1 or H4 verdict
  only counts if it holds on New York close bars and on the broker's own
  clock.
- The store holds no data before 2016-01-04, so a strategy that needs 200
  bars of warmup cannot trade before 2016-10. Once older years land in the
  same root, a re-run gives different 2016 trades. run() therefore refuses
  to replace an existing result file unless --overwrite is passed.
- Stop exits pay a fixed slippage even when the M1 bar runs far past the
  stop. Small: at most -0.25 R over R2's 13 stop-outs.

Periods: the owner's rule of 2026-11-08 is that only the last 6 years count.
- Period 1 (p1, build), 2020-11-01 .. 2024-11-01: ideas are tried and
  developed here.
- Period 2 (p2, test), 2024-11-01 .. 2026-11-06: each strategy is judged
  here once, after its rules are frozen and committed.
- Older bars are loaded only to warm up indicators such as a 200-day
  average. They never count in a verdict.
- Results written before 2026-11-08 used the old 10-year periods (2016-2021
  and 2021-2026). Their keys name their own years.

Gate (judged on p2):
- at least 60 trades;
- PF >= 1.2 after costs;
- no calendar quarter carrying more than half the net R.

subscription_entitlements.py still states the older 10-year Gate A; it must
be aligned before any strategy from this lab reaches the app. p2 was already
partly seen by earlier runs (2021-11..2026-11). It is clean only for
strategies designed from now on without looking at it.

Gate A is a screen, not a certificate. With R2's trade shape it passes a
strategy that has no edge 4-9% of the time, so across 20 or more tries a
false pass is likely. At 100 trades it also rejects a real +0.05 R edge
about two times in three. A strategy is certified only by a pre-registered
holdout that is used once. The holdout is judged against a control that
keeps the trades' clustering, with a correction for the number of tries.

Usage (from backend/):
  python scripts/video_strategy_lab.py --strategy ttc_50ema_pullback
  python scripts/video_strategy_lab.py --strategy all --symbols EURUSD,GBPUSD
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from history_source import get_frame  # noqa: E402

DEFAULT_ROOT = Path(__file__).resolve().parents[1] / "data" / "history" / "dukascopy"
OUT_DIR = Path(__file__).resolve().parents[1] / "data" / "validation" / "video"

# The owner's rule (2026-11-08): only the last 6 years count. Build on the
# first 4, test once on the last 2. Older bars only warm up indicators.
START = "2020-11-01"
SPLIT = "2024-11-01"
END = "2026-11-06"

# (spread pips, slippage pips) - first five identical to validate_on_dukascopy.
COSTS: dict[str, tuple[float, float]] = {
    "EURUSD": (1.0, 0.3),
    "GBPUSD": (1.4, 0.3),
    "USDJPY": (1.2, 0.3),
    "AUDJPY": (2.0, 0.3),
    "XAUUSD": (3.0, 1.0),
    "AUDUSD": (1.2, 0.3),
    "USDCHF": (1.5, 0.3),
    "USDCAD": (1.6, 0.3),
    "NZDUSD": (1.6, 0.3),
    "EURJPY": (1.6, 0.3),
    "GBPJPY": (2.5, 0.3),
    "CADJPY": (2.2, 0.3),
    "CHFJPY": (2.5, 0.3),
    "NZDJPY": (2.5, 0.3),
    "EURGBP": (1.4, 0.3),
    "EURAUD": (2.2, 0.3),
    "GBPAUD": (3.0, 0.3),
}
DEFAULT_SYMBOLS = ["EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCHF", "USDCAD", "AUDJPY", "XAUUSD"]

GATE_MIN_TRADES = 60  # in the 2-year test period
GATE_MIN_PF = 1.2
GATE_MAX_QUARTER_SHARE = 0.5  # no calendar quarter of the test may carry more than half the net R


def pip_size(symbol: str) -> float:
    if symbol.endswith("JPY"):
        return 0.01
    if symbol.startswith("XAU"):
        return 0.10
    return 0.0001


@dataclass
class Order:
    """A strategy's decision at the close of bar i."""

    direction: int  # +1 long, -1 short
    stop: float  # chart (bid) level
    target: float | None = None  # chart (bid) level, None = no fixed target
    tag: str = ""
    intrabar_stop: bool = True  # False: stop only acts on closes, via manage()


@dataclass
class Trade:
    symbol: str
    direction: int
    signal_time: str
    entry_time: str
    entry: float
    stop: float
    target: float | None
    exit_time: str = ""
    exit: float = 0.0
    reason: str = ""
    r: float = 0.0
    bars_held: int = 0
    tag: str = ""


class Strategy:
    """Base class. Subclasses set name/timeframe/source and implement
    prepare() (vectorised indicators) and entry(); manage() is optional."""

    name = "base"
    timeframe = "H4"
    source = ""
    notes = ""
    warmup = 300

    def prepare(self, bars: pd.DataFrame) -> pd.DataFrame:
        return bars

    def entry(self, bars: pd.DataFrame, i: int) -> Order | None:
        raise NotImplementedError

    def manage(self, bars: pd.DataFrame, j: int, trade: Trade, state: dict):
        """Called at the close of every bar j >= entry bar while in a trade.
        Return None (hold), "exit" (exit at next open), or a float (new stop
        level; the lab only lets a stop move in the trade's favour)."""
        return None


# --------------------------------------------------------------------------- engine


def _fmt(ts) -> str:
    return pd.Timestamp(ts).strftime("%Y-%m-%d %H:%M")


def simulate(strategy: Strategy, symbol: str, bars: pd.DataFrame, m1: pd.DataFrame) -> list[Trade]:
    spread_pips, slip_pips = COSTS[symbol]
    pip = pip_size(symbol)
    spread = spread_pips * pip
    slip = slip_pips * pip

    strategy.symbol = symbol
    strategy.pip = pip
    bars = strategy.prepare(bars.copy())
    tf_open = bars["open"].to_numpy()
    tf_index = bars.index
    start_ts = pd.Timestamp(START, tz="UTC")
    first = int(tf_index.searchsorted(start_ts))

    m_t = m1.index.asi8
    m_o = m1["open"].to_numpy()
    m_h = m1["high"].to_numpy()
    m_l = m1["low"].to_numpy()
    bar_edges = m1.index.searchsorted(tf_index)  # first M1 row of each TF bar

    trades: list[Trade] = []
    n = len(bars)
    i = max(first, 1)
    while i < n - 1:
        order = strategy.entry(bars, i)
        if order is None:
            i += 1
            continue
        d = order.direction
        e = i + 1  # entry bar
        fill = tf_open[e] + (spread + slip if d > 0 else -slip)
        stop = float(order.stop)
        target = None if order.target is None else float(order.target)
        risk = (fill - stop) if d > 0 else (stop + slip - fill)
        if not (risk > 0) or (target is not None and ((target - fill) * d) <= 0):
            i += 1
            continue
        trade = Trade(
            symbol=symbol,
            direction=d,
            signal_time=_fmt(tf_index[i]),
            entry_time=_fmt(tf_index[e]),
            entry=fill,
            stop=stop,
            target=target,
            tag=order.tag,
        )
        state: dict = {}
        exit_price = None
        resume_i = None
        j = e
        while j < n:
            lo, hi = bar_edges[j], (bar_edges[j + 1] if j + 1 < n else len(m_t))
            if hi > lo:
                h = m_h[lo:hi]
                l = m_l[lo:hi]
                o = m_o[lo:hi]
                if not order.intrabar_stop:
                    sl_hit = np.zeros(len(h), dtype=bool)
                elif d > 0:
                    sl_hit = l <= stop
                else:
                    sl_hit = (h + spread) >= stop
                if d > 0:
                    tp_hit = (h >= target) if target is not None else np.zeros_like(sl_hit)
                else:
                    tp_hit = ((l + spread) <= target) if target is not None else np.zeros_like(sl_hit)
                k_sl = int(np.argmax(sl_hit)) if sl_hit.any() else -1
                k_tp = int(np.argmax(tp_hit)) if tp_hit.any() else -1
                if k_sl >= 0 and (k_tp < 0 or k_sl <= k_tp):
                    if d > 0:
                        exit_price = min(stop, o[k_sl]) - slip
                    else:
                        exit_price = max(stop, o[k_sl] + spread) + slip
                    trade.reason = "stop"
                    trade.exit_time = _fmt(m1.index[lo + k_sl])
                    break
                if k_tp >= 0:
                    if d > 0:
                        exit_price = max(target, o[k_tp])
                    else:
                        exit_price = min(target, o[k_tp] + spread)
                    trade.reason = "target"
                    trade.exit_time = _fmt(m1.index[lo + k_tp])
                    break
            # bar j closed without stop/target: let the strategy manage it
            if j + 1 >= n:
                break
            action = strategy.manage(bars, j, trade, state)
            if action == "exit":
                nxt = tf_open[j + 1]
                exit_price = (nxt - slip) if d > 0 else (nxt + spread + slip)
                trade.reason = "rule_exit"
                trade.exit_time = _fmt(tf_index[j + 1])
                resume_i = j  # a new signal at this close may enter at the same open
                j += 1
                break
            if isinstance(action, (int, float)) and not isinstance(action, bool):
                new_stop = float(action)
                if (d > 0 and new_stop > stop) or (d < 0 and new_stop < stop):
                    stop = new_stop
            j += 1
        if exit_price is None:  # data ended in the trade: close at last price
            last = m1["close"].iloc[-1]
            exit_price = last if d > 0 else last + spread
            trade.reason = "end_of_data"
            trade.exit_time = _fmt(m1.index[-1])
            j = n - 1
        pnl = (exit_price - fill) * d
        trade.exit = float(exit_price)
        trade.r = float(pnl / risk)
        trade.bars_held = int(j - e + 1)
        trades.append(trade)
        # next signal only after this position is closed
        exit_ts = pd.Timestamp(trade.exit_time, tz="UTC")
        if resume_i is not None:
            i = max(i + 1, resume_i)
        else:
            i = max(i + 1, int(tf_index.searchsorted(exit_ts, side="right")) - 1)
    return trades


# --------------------------------------------------------------------------- metrics


def metrics(rs: list[float]) -> dict:
    if not rs:
        return {"trades": 0, "pf": None, "net_r": 0.0, "win_rate": None, "avg_r": None}
    a = np.array(rs)
    gains = a[a > 0].sum()
    losses = -a[a < 0].sum()
    pf = float(gains / losses) if losses > 0 else math.inf
    return {
        "trades": int(len(a)),
        "pf": round(pf, 4) if math.isfinite(pf) else "inf",
        "net_r": round(float(a.sum()), 2),
        "win_rate": round(float((a > 0).mean()), 4),
        "avg_r": round(float(a.mean()), 4),
    }


def period_labels() -> tuple[str, str]:
    """Report keys for the two periods, naming their own years (p1_2016_2021,
    p2_2021_2026 with the default dates), so a holdout result can never be
    mistaken for the main one. Result files written before 2026-11-08 use
    the old keys unseen_* / design_*."""
    return f"p1_{START[:4]}_{SPLIT[:4]}", f"p2_{SPLIT[:4]}_{END[:4]}"


def period_report(trades: list[Trade]) -> dict:
    """p1 = build period, p2 = test period. The gate is judged on p2 only."""
    split = pd.Timestamp(SPLIT)
    p1 = [t for t in trades if pd.Timestamp(t.entry_time) < split]
    p2 = [t for t in trades if pd.Timestamp(t.entry_time) >= split]
    by_quarter: dict[str, float] = {}
    for t in p2:
        ts = pd.Timestamp(t.entry_time)
        q = f"{ts.year}Q{(ts.month - 1) // 3 + 1}"
        by_quarter[q] = by_quarter.get(q, 0.0) + t.r
    test = metrics([t.r for t in p2])
    net = test["net_r"]
    top_share = round(max(by_quarter.values()) / net, 3) if (net > 0 and by_quarter) else None
    pf = test["pf"]
    pf_ok = pf == "inf" or (pf is not None and pf >= GATE_MIN_PF)
    gate = {
        "trades_ok": test["trades"] >= GATE_MIN_TRADES,
        "pf_ok": bool(pf_ok),
        "not_one_quarter": top_share is not None and top_share <= GATE_MAX_QUARTER_SHARE,
    }
    gate["pass"] = all(gate.values())
    a_key, b_key = period_labels()
    return {
        "periods": {a_key: [START, SPLIT], b_key: [SPLIT, END]},
        a_key: metrics([t.r for t in p1]),
        b_key: test,
        "full": metrics([t.r for t in trades]),
        "p2_by_quarter_r": {k: round(v, 2) for k, v in sorted(by_quarter.items())},
        "p2_top_quarter_share": top_share,
        "gate_a": gate,
    }


# --------------------------------------------------------------------------- runner


def run(strategy: Strategy, symbols: list[str], root: Path, tag: str = "",
        overwrite: bool = False) -> dict:
    """Run one strategy on each symbol. Results go to OUT_DIR/<name>.json, or
    <name>__<tag>.json when a tag is given, so a holdout or partial-symbol run
    never overwrites the main result file. An existing file is only replaced
    with overwrite=True: the same command can give different trades once
    more history lands in the store."""
    stem = f"{strategy.name}__{tag}" if tag else strategy.name
    target = OUT_DIR / f"{stem}.json"
    if target.exists() and not overwrite:
        raise SystemExit(f"{target} exists; pass a new --tag, or --overwrite to replace it")
    a_key, b_key = period_labels()
    out: dict = {
        "strategy": strategy.name,
        "timeframe": strategy.timeframe,
        "source": strategy.source,
        "notes": strategy.notes,
        "costs": {s: COSTS[s] for s in symbols},
        "symbols": {},
    }
    all_trades: list[Trade] = []
    for sym in symbols:
        tf = get_frame(sym, strategy.timeframe, START, END, warmup_bars=strategy.warmup,
                       root=root, allow_unverified=True)
        m1 = get_frame(sym, "M1", START, END, root=root, allow_unverified=True)
        trades = simulate(strategy, sym, tf, m1)
        all_trades.extend(trades)
        out["symbols"][sym] = period_report(trades)
        rep = out["symbols"][sym]
        print(f"  {strategy.name:32s} {sym}  {a_key} {rep[a_key]}  "
              f"{b_key} {rep[b_key]}  gate={rep['gate_a']['pass']}", flush=True)
    out["pooled"] = period_report(all_trades)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(out, indent=1))
    pd.DataFrame([asdict(t) for t in all_trades]).to_csv(OUT_DIR / f"{stem}_trades.csv", index=False)
    return out


def main(argv: list[str] | None = None) -> int:
    from research_strategies import RESEARCH
    from video_strategies import REGISTRY

    REGISTRY = {**REGISTRY, **RESEARCH}

    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--strategy", required=True, help="name in REGISTRY, or 'all'")
    ap.add_argument("--symbols", default=",".join(DEFAULT_SYMBOLS))
    ap.add_argument("--root", default=str(DEFAULT_ROOT))
    ap.add_argument("--start", default=START, help="first signal date (default %(default)s)")
    ap.add_argument("--split", default=SPLIT, help="start of the second period (default %(default)s)")
    ap.add_argument("--end", default=END, help="end of data (default %(default)s)")
    ap.add_argument("--tag", default="", help="output suffix; required unless the run uses the "
                    "default dates and default symbols, so the main result is never overwritten")
    ap.add_argument("--overwrite", action="store_true", help="replace an existing result file")
    args = ap.parse_args(argv)
    names = list(REGISTRY) if args.strategy == "all" else args.strategy.split(",")
    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    custom = (args.start, args.split, args.end) != (START, SPLIT, END) or symbols != DEFAULT_SYMBOLS
    if custom and not args.tag:
        ap.error("this run differs from the main configuration (dates or symbols): pass --tag")
    _set_periods(args.start, args.split, args.end)
    summary = {}
    for name in names:
        print(f"== {name}", flush=True)
        res = run(REGISTRY[name](), symbols, Path(args.root), tag=args.tag, overwrite=args.overwrite)
        summary[name] = res["pooled"]
        p = res["pooled"]
        a_key, b_key = period_labels()
        print(f"  POOLED {a_key} {p[a_key]} {b_key} {p[b_key]} "
              f"gate={p['gate_a']}", flush=True)
    return 0


def _set_periods(start: str, split: str, end: str) -> None:
    """Point the module-level dates used by simulate/period_report/run at a
    holdout range (e.g. 2010-01-01 .. 2016-01-01)."""
    global START, SPLIT, END
    if not (pd.Timestamp(start) <= pd.Timestamp(split) <= pd.Timestamp(end)):
        raise SystemExit(f"need start <= split <= end, got {start} {split} {end}")
    START, SPLIT, END = start, split, end


if __name__ == "__main__":
    raise SystemExit(main())
