"""Replay one order on Dukascopy M1 BID bars, minute by minute.

Shared by the Telegram signal audit and the chart-reader test
(chart_reader_test.py). Rules, fixed 2026-11-08 before any result:

- Bars are M1 BID in true UTC (get_frame(server_timezone=None)). An
  instruction takes effect on the first bar that STARTS after its time.
- Market entry: that bar's open. A buy pays spread + slippage (ask), a sell
  pays slippage.
- Limit entry: a buy fills when the ask (bid + spread) reaches the price, at
  the price, or at the open if the bar opens through it. A sell fills when
  the bid reaches the price. No slippage.
- Stop entry: a buy fills when the ask reaches the price, at the price or
  the open if worse, plus slippage. A sell mirrors this on the bid.
- A pending order expires at the first cancel or close event, or 48 h after
  the call.
- The SL applies from the time it is given. A long SL triggers on the bid,
  a short SL on the ask. A gap fills at the open. Stop exits pay slippage.
- The TP is a limit order: long on the bid, short on the ask.
- When one bar touches both SL and TP, the SL is assumed, unless the bar
  opens beyond the TP.
- On the bar where a limit or stop entry fills, only the SL is checked.
- Events after the fill:
  - breakeven: SL to the fill price
  - move_sl, set_tp
  - close_all: at that bar's open
  - close_partial: half of what is open
  - time stop: 7 days after the fill
- R = (exit - fill) * side / |fill - first SL|. It is None when there is no
  SL, or the SL is on the wrong side of the fill.
- Costs: video_strategy_lab.COSTS, plus typical spreads for crosses missing
  there. Crosses without their own data are synthesised from two USD legs.
  Synthesised bars are open/close only, so their ranges are understated.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import video_strategy_lab as lab  # noqa: E402
from history_source import get_frame  # noqa: E402

ROOT = Path("C:/Users/hamzehabuzir/Desktop/the powr/forex-ai-platform/backend/data/history/dukascopy")
DIRECT = {"XAUUSD", "EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCHF", "USDCAD", "NZDUSD",
          "AUDJPY", "EURJPY", "GBPJPY"}
SYNTH = {
    "EURAUD": ("EURUSD", "AUDUSD", "/"), "GBPAUD": ("GBPUSD", "AUDUSD", "/"),
    "EURNZD": ("EURUSD", "NZDUSD", "/"), "GBPNZD": ("GBPUSD", "NZDUSD", "/"),
    "AUDNZD": ("AUDUSD", "NZDUSD", "/"), "EURGBP": ("EURUSD", "GBPUSD", "/"),
    "EURCAD": ("EURUSD", "USDCAD", "*"), "GBPCAD": ("GBPUSD", "USDCAD", "*"),
    "AUDCAD": ("AUDUSD", "USDCAD", "*"), "NZDCAD": ("NZDUSD", "USDCAD", "*"),
    "EURCHF": ("EURUSD", "USDCHF", "*"), "GBPCHF": ("GBPUSD", "USDCHF", "*"),
    "AUDCHF": ("AUDUSD", "USDCHF", "*"), "NZDCHF": ("NZDUSD", "USDCHF", "*"),
    "CADCHF": ("USDCHF", "USDCAD", "/"), "CADJPY": ("USDJPY", "USDCAD", "/"),
    "CHFJPY": ("USDJPY", "USDCHF", "/"), "NZDJPY": ("NZDUSD", "USDJPY", "*"),
}
EXTRA_COSTS = {"EURNZD": (3.5, 0.3), "GBPNZD": (4.5, 0.3), "AUDNZD": (2.5, 0.3), "EURCAD": (2.5, 0.3),
               "GBPCAD": (3.5, 0.3), "AUDCAD": (2.0, 0.3), "NZDCAD": (3.0, 0.3), "EURCHF": (1.8, 0.3),
               "GBPCHF": (3.0, 0.3), "AUDCHF": (2.0, 0.3), "NZDCHF": (3.0, 0.3), "CADCHF": (2.5, 0.3)}
PENDING_EXPIRY = 48 * 3600
TIME_STOP = 7 * 86400
COST_MULT = 1.0  # robustness runs set this to 2.0
_cache: dict = {}


def cost(sym: str) -> tuple[float, float]:
    sp, sl = lab.COSTS.get(sym) or EXTRA_COSTS.get(sym) or (3.0, 0.5)
    pip = lab.pip_size(sym)
    return sp * pip * COST_MULT, sl * pip * COST_MULT


def m1(sym: str, start: str = "2017-01-01", end: str = "2026-12-01"):
    """(time epoch s, open, high, low, close) numpy arrays, true UTC."""
    key = (sym, start, end)
    if key in _cache:
        return _cache[key]
    arr = None
    if sym in DIRECT:
        f = get_frame(sym, "M1", start, end, server_timezone=None, root=ROOT, allow_unverified=True)
        arr = (f["time"].to_numpy(np.int64), *(f[k].to_numpy(np.float64) for k in ("open", "high", "low", "close")))
        del f
    elif sym in SYNTH:
        a, b, op = SYNTH[sym]
        A, B = m1(a, start, end), m1(b, start, end)
        if A is not None and B is not None:
            t, ia, ib = np.intersect1d(A[0], B[0], return_indices=True)
            if op == "/":
                o, c = A[1][ia] / B[1][ib], A[4][ia] / B[4][ib]
            else:
                o, c = A[1][ia] * B[1][ib], A[4][ia] * B[4][ib]
            arr = (t, o, np.maximum(o, c), np.minimum(o, c), c)
    _cache[key] = arr
    return arr


def bar_after(T, t: int) -> int:
    return int(np.searchsorted(T, t, side="right"))


def usd_per_001(sym: str, diff: float, exit_px: float) -> float | None:
    """USD profit of 0.01 lot for a price difference (quote units)."""
    if sym == "XAUUSD":
        return diff * 1.0
    if sym.endswith("USD"):
        return diff * 1000.0
    if sym.startswith("USD"):
        return diff * 1000.0 / exit_px
    return None


def sim_unit(sym, side, otype, price, t_call, sl0, t_sl, tp0, events, data=None):
    """Simulate one unit of one order.

    side "buy"/"sell"; otype "market"/"limit"/"stop"; price is None for a
    market order; t_call is UTC epoch seconds; sl0/tp0 are levels or None;
    t_sl is when the SL was given (None = with the call); events is a list
    of (t_utc, action, price) with actions breakeven, move_sl, set_tp,
    close_all, close_partial, cancel_pending.
    """
    data = data if data is not None else m1(sym)
    if data is None:
        return {"status": "no_data"}
    T, O, H, L, C = data
    spread, slip = cost(sym)
    d = 1 if side == "buy" else -1
    i0 = bar_after(T, t_call)
    if i0 >= len(T) or T[i0] - t_call > 4 * 86400:
        return {"status": "no_data"}
    stops = [t for t, a, _ in events if a in ("cancel_pending", "close_all") and t is not None and t >= t_call]
    i_end = bar_after(T, min(stops + [t_call + PENDING_EXPIRY]))
    if otype == "market" or price is None:
        j = i0
        fill = O[j] + (spread + slip if d > 0 else -slip)
        kind = "market"
    else:
        seg = slice(i0, i_end)
        if otype == "limit":
            hit = (L[seg] + spread <= price) if d > 0 else (H[seg] >= price)
        else:
            hit = (H[seg] + spread >= price) if d > 0 else (L[seg] <= price)
        if not hit.any():
            return {"status": "not_filled"}
        j = i0 + int(np.argmax(hit))
        if otype == "limit":
            fill = min(price, O[j] + spread) if d > 0 else max(price, O[j])
        else:
            fill = (max(price, O[j] + spread) + slip) if d > 0 else (min(price, O[j]) - slip)
        kind = otype
    t_fill = int(T[j])
    cur_sl = sl0 if (sl0 is not None and (t_sl is None or t_sl <= t_fill)) else None
    first_sl = sl0
    cur_tp = tp0
    timeline = []
    if sl0 is not None and t_sl is not None and t_sl > t_fill:
        timeline.append((bar_after(T, t_sl), "set_sl", sl0))
    for t, a, p in events:
        if t is None or t < t_fill or a in ("cancel_pending", "activated_notice", "other", "add_entry"):
            continue
        timeline.append((bar_after(T, t), a, p))
    timeline.append((bar_after(T, t_fill + TIME_STOP), "time_stop", None))
    timeline.sort(key=lambda x: x[0])
    size = 1.0
    pieces = []
    a = j
    for k, action, p in timeline + [(len(T), "data_end", None)]:
        k = max(k, a)
        b = min(k, len(T))
        if b > a:
            lo = a + 1 if (a == j and kind != "market") else a
            sl_hit = np.zeros(b - a, dtype=bool)
            tp_hit = np.zeros(b - a, dtype=bool)
            if cur_sl is not None:
                sl_hit = (L[a:b] <= cur_sl) if d > 0 else (H[a:b] + spread >= cur_sl)
            if cur_tp is not None and b > lo:
                tp_hit[lo - a:] = (H[lo:b] >= cur_tp) if d > 0 else (L[lo:b] + spread <= cur_tp)
            anyhit = sl_hit | tp_hit
            if anyhit.any():
                q = a + int(np.argmax(anyhit))
                beyond_tp = cur_tp is not None and ((O[q] >= cur_tp) if d > 0 else (O[q] + spread <= cur_tp))
                if sl_hit[q - a] and not (tp_hit[q - a] and beyond_tp):
                    px = (min(cur_sl, O[q]) - slip) if d > 0 else (max(cur_sl, O[q] + spread) + slip)
                    moved = first_sl is not None and abs(cur_sl - first_sl) > 1e-9
                    pieces.append((size, px, "moved_sl" if moved else "sl", int(T[q])))
                else:
                    px = max(cur_tp, O[q]) if d > 0 else min(cur_tp, O[q] + spread)
                    pieces.append((size, px, "tp", int(T[q])))
                size = 0.0
                break
        if k >= len(T):
            if size > 0:
                q = len(T) - 1
                px = C[q] - slip if d > 0 else C[q] + spread + slip
                pieces.append((size, px, "data_end", int(T[q])))
                size = 0.0
            break
        a = k
        if action == "set_sl":
            cur_sl = p
        elif action == "breakeven":
            cur_sl = fill
        elif action == "move_sl" and p is not None:
            cur_sl = p
            if first_sl is None:
                first_sl = p
        elif action == "set_tp" and p is not None:
            cur_tp = p
        elif action in ("close_all", "time_stop"):
            px = O[k] - slip if d > 0 else O[k] + spread + slip
            pieces.append((size, px, "close" if action == "close_all" else "time_stop", int(T[k])))
            size = 0.0
            break
        elif action == "close_partial":
            half = size / 2
            px = O[k] - slip if d > 0 else O[k] + spread + slip
            pieces.append((half, px, "partial", int(T[k])))
            size -= half
    pnl = sum(s * (px - fill) * d for s, px, _, _ in pieces)
    risk = abs(fill - first_sl) if first_sl is not None else None
    if first_sl is not None and ((d > 0 and first_sl >= fill) or (d < 0 and first_sl <= fill)):
        risk = None
    exit_t = pieces[-1][3] if pieces else None
    last_px = pieces[-1][1] if pieces else fill
    return {
        "status": "filled", "fill": float(fill), "fill_kind": kind, "t_fill": t_fill,
        "pnl_price": float(pnl), "points": float(pnl / lab.pip_size(sym)),
        "R": (float(pnl / risk) if risk else None),
        "risk_points": (float(risk / lab.pip_size(sym)) if risk else None),
        "usd_001": usd_per_001(sym, pnl, last_px), "exit_reason": pieces[-1][2] if pieces else None,
        "t_exit": exit_t, "hold_min": ((exit_t - t_fill) / 60 if exit_t else None),
    }
