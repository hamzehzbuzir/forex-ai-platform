"""R7: Claude as a discretionary chart reader on gold. Pre-registered
2026-11-08, before any decision was run.

Question: when Claude reads anonymised H4/H1/M15 gold charts top-down and
marks buy and sell zones the way it would for someone who sent it the
charts, does the one trade it picks per decision make money after costs?
And does its choice of direction beat chance?

The owner asked for this ("make a strategy from how you read the chart").

Why the test is clean
- The test window starts after the model's training cutoff (June 2026).
  Decisions run from 2026-07-06 to the end of the data (2026-11-05), so the
  model cannot remember what gold did next.
- Charts carry no dates, and prices are rescaled so the decision price reads
  1000.0. The absolute level gives nothing away.
- Each decision runs in a fresh agent that may use the Read tool on its own
  three images only, in a folder named by a random token. Tool use is
  audited from the workflow journal; any other tool use voids that decision.
- The prompt and every parameter below were fixed and committed before the
  run, and are not changed after any result.

Schedule: every weekday at 07:00 and 12:00 UTC, provided at least 10 M1 bars
exist in the 30 minutes before. Charts use only M1 bars that closed before
the decision. The last candle on each chart is the forming one.

Plan: either no_trade, or one order: side, market (now) or limit (entry),
stop_loss and take_profit.

Execution: m1_replay.py rules.
- A limit order is valid until 12:00 UTC for the 07:00 decision and until
  17:00 UTC for the 12:00 decision.
- A trade still open at 20:45 UTC the same day closes at market.
- Costs: XAUUSD spread 0.30 + slippage 0.10 (lab COSTS).
- Invalid geometry counts as no_trade and is reported:
  - a buy with SL >= entry or TP <= entry, or the mirror for a sell;
  - any missing level.

Controls
- C_rand: each valid plan keeps its time, order type, entry distance from
  the decision price, SL distance and TP distance. Only the side is drawn
  at random (50/50), with the geometry mirrored. 10,000 draws, seed
  20261108.
- Mirror: every plan with the opposite side.

Pass rule. All of these must hold:
  1. at least 60 filled trades;
  2. PF in R >= 1.2, and net R > 0, after costs;
  3. C_rand p < 0.05 for PF (p = share of draws whose PF >= Claude's);
  4. no calendar month carries more than 50% of the net R;
  5. PF > 1.0 with costs doubled.
A pass makes R7 a candidate for a demo forward test, never real money. A
fail closes R7.

Usage (from backend/):
  python scripts/chart_reader_test.py prepare --out <dir> [--start 2026-07-06 --end 2026-11-06]
  python scripts/chart_reader_test.py evaluate --plans <plans.json> --manifest <dir>/manifest_private.json --out <dir>
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import secrets
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import chart_render  # noqa: E402
import m1_replay  # noqa: E402
from history_source import get_frame  # noqa: E402

SYMBOL = "XAUUSD"
TEST_START, TEST_END = "2026-07-06", "2026-11-06"
SLOTS = {"07:00": ("12:00", "London is about to open (07:00-08:00 UTC)."),
         "12:00": ("17:00", "New York opens soon; US data often comes out at 12:30-13:30 UTC.")}
CLOSE_AT = "20:45"
SEED = 20261108
DRAWS = 10000

PROMPT = """You are an experienced discretionary gold trader. A friend sends you three XAUUSD (gold) charts and asks what you would tell anyone who sends you charts: where are the buy zones and the sell zones, and is there a trade for the next few hours?

About the charts:
- Dates are hidden and prices are rescaled so the current price reads 1000.0 (1.0 on these charts = 0.1% of the price).
- The last candle on each chart is still forming. Everything after it is the unknown future.
- Dotted vertical lines mark day boundaries on H4 and H1, and 4-hour blocks on M15.
- Average candle range on these charts: H4 {h4r}, H1 {h1r}, M15 {m15r}.

Read them top-down:
1. {dir}/h4.png - H4, 120 candles (about 20 trading days): trend and the main zones.
2. {dir}/h1.png - H1, 120 candles (about 5 days): structure and nearer zones.
3. {dir}/m15.png - M15, 128 candles (about 32 hours): where price is now against those zones, and the entry.

It is {weekday} {hhmm} UTC. {session}

Then give ONE plan:
- "no_trade" if there is no clean setup; or
- "trade": side (buy or sell), order_type "market" (enter now at about 1000.0) or "limit" (enter only if price comes to your zone), and entry, stop_loss and take_profit in the chart's price units, with one decimal.
A limit order stays valid until {valid_until} UTC. A trade still open at 20:45 UTC today is closed at market. A round trip costs about {cost} on these charts (spread plus slippage).

Rules: use only the Read tool, and only on the three image files above. Do not open any other file, list folders, run commands or search the web. Read the price axis labels carefully."""

PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "h4_read": {"type": "string"},
        "h1_read": {"type": "string"},
        "m15_read": {"type": "string"},
        "buy_zones": {"type": "array", "items": {"type": "array", "items": {"type": "number"}}},
        "sell_zones": {"type": "array", "items": {"type": "array", "items": {"type": "number"}}},
        "decision": {"type": "string", "enum": ["no_trade", "trade"]},
        "side": {"type": ["string", "null"], "enum": ["buy", "sell", None]},
        "order_type": {"type": ["string", "null"], "enum": ["market", "limit", None]},
        "entry": {"type": ["number", "null"]},
        "stop_loss": {"type": ["number", "null"]},
        "take_profit": {"type": ["number", "null"]},
        "confidence": {"type": "number"},
        "reason": {"type": "string"},
    },
    "required": ["h4_read", "h1_read", "m15_read", "buy_zones", "sell_zones", "decision", "side",
                 "order_type", "entry", "stop_loss", "take_profit", "confidence", "reason"],
}


def load_m1(start: str, end: str) -> pd.DataFrame:
    f = get_frame(SYMBOL, "M1", start, end, server_timezone=None, root=m1_replay.ROOT, allow_unverified=True)
    return f[["open", "high", "low", "close"]]


def decision_times(m1: pd.DataFrame, start: str, end: str) -> list[pd.Timestamp]:
    out = []
    for day in pd.date_range(start, end, freq="D", tz="UTC", inclusive="left"):
        if day.weekday() >= 5:
            continue
        for hhmm in SLOTS:
            t = day + pd.Timedelta(hours=int(hhmm[:2]), minutes=int(hhmm[3:]))
            recent = m1[(m1.index >= t - pd.Timedelta(minutes=30)) & (m1.index < t)]
            if len(recent) >= 10:
                out.append(t)
    return out


def prepare(out: Path, start: str, end: str) -> None:
    m1 = load_m1((pd.Timestamp(start) - pd.Timedelta(days=60)).strftime("%Y-%m-%d"), end)
    salt = secrets.token_hex(16)
    public, private = [], []
    img_root = out / "images"
    for t in decision_times(m1, start, end):
        token = hashlib.sha256((salt + t.isoformat()).encode()).hexdigest()[:12]
        info = chart_render.decision_charts(m1, t, img_root / token)
        hhmm = t.strftime("%H:%M")
        valid_until, session = SLOTS[hhmm]
        item = {"token": token, "dir": str((img_root / token).as_posix()), "weekday": t.strftime("%A"),
                "hhmm": hhmm, "session": session, "valid_until": valid_until,
                "h4r": info["h4_avg_range"], "h1r": info["h1_avg_range"], "m15r": info["m15_avg_range"],
                "cost": round(0.5 * info["scale"], 2)}
        public.append(item)
        private.append({**item, "t_dec": t.isoformat(), "p0": info["p0"], "scale": info["scale"]})
    (out / "decisions_public.json").write_text(json.dumps(public, indent=1))
    (out / "manifest_private.json").write_text(json.dumps({"salt": salt, "decisions": private}, indent=1))
    print(f"prepared {len(public)} decisions in {img_root}")


def prompt_for(item: dict) -> str:
    return PROMPT.format(**{k: item[k] for k in ("h4r", "h1r", "m15r", "dir", "weekday", "hhmm", "session",
                                                    "valid_until", "cost")})


# ------------------------------------------------------------------ evaluation
def to_real(plan: dict, scale: float) -> dict | None:
    """Chart units -> real prices. None if the plan is not a valid trade."""
    if plan.get("decision") != "trade":
        return None
    side, ot = plan.get("side"), plan.get("order_type")
    e, s, tp = plan.get("entry"), plan.get("stop_loss"), plan.get("take_profit")
    if side not in ("buy", "sell") or ot not in ("market", "limit") or s is None or tp is None:
        return {"invalid": "missing side, order type or levels"}
    if ot == "limit" and e is None:
        return {"invalid": "limit without entry"}
    e_ref = e if e is not None else 1000.0
    if side == "buy" and not (s < e_ref < tp):
        return {"invalid": "buy geometry"}
    if side == "sell" and not (tp < e_ref < s):
        return {"invalid": "sell geometry"}
    k = 1.0 / scale
    return {"side": side, "order_type": ot, "entry": (e * k if ot == "limit" else None),
            "entry_ref": e_ref * k, "sl": s * k, "tp": tp * k}


def mirror(p: dict, p0: float) -> dict:
    """Same distances from the decision price, opposite side."""
    side = "sell" if p["side"] == "buy" else "buy"
    def flip(x):
        return None if x is None else 2 * p0 - x
    return {**p, "side": side, "entry": flip(p["entry"]), "entry_ref": flip(p["entry_ref"]),
            "sl": flip(p["sl"]), "tp": flip(p["tp"])}


def simulate(p: dict, t_dec: pd.Timestamp, data) -> dict:
    hhmm = t_dec.strftime("%H:%M")
    valid_until = t_dec.normalize() + pd.Timedelta(hours=int(SLOTS[hhmm][0][:2]))
    close_at = t_dec.normalize() + pd.Timedelta(hours=int(CLOSE_AT[:2]), minutes=int(CLOSE_AT[3:]))
    events = [(int(valid_until.timestamp()), "cancel_pending", None), (int(close_at.timestamp()), "close_all", None)]
    if p["order_type"] == "market":
        events = events[1:]
    return m1_replay.sim_unit(SYMBOL, p["side"], p["order_type"], p["entry"], int(t_dec.timestamp()),
                              p["sl"], None, p["tp"], events, data=data)


def pf(r) -> float:
    a = np.asarray([x for x in r if x is not None and not (isinstance(x, float) and math.isnan(x))], dtype=float)
    g, l = a[a > 0].sum(), -a[a < 0].sum()
    return float(g / l) if l > 0 else (math.inf if g > 0 else float("nan"))


def evaluate(plans_path: Path, manifest_path: Path, out: Path) -> dict:
    plans = json.loads(plans_path.read_text(encoding="utf-8"))
    man = {d["token"]: d for d in json.loads(manifest_path.read_text())["decisions"]}
    times = sorted(pd.Timestamp(d["t_dec"]) for d in man.values())
    m1 = load_m1((times[0] - pd.Timedelta(days=1)).strftime("%Y-%m-%d"),
                 (times[-1] + pd.Timedelta(days=2)).strftime("%Y-%m-%d"))
    data = (np.asarray(m1.index.asi8 // 10**9, dtype=np.int64), *(m1[k].to_numpy() for k in ("open", "high", "low", "close")))
    rows = []
    for token, d in sorted(man.items(), key=lambda kv: kv[1]["t_dec"]):
        t_dec = pd.Timestamp(d["t_dec"])
        plan = plans.get(token)
        row = {"token": token, "t_dec": d["t_dec"], "hhmm": d["hhmm"], "month": d["t_dec"][:7]}
        if plan is None:
            rows.append({**row, "status": "missing_plan"})
            continue
        if plan.get("_void"):
            rows.append({**row, "status": "void_tool_use"})
            continue
        p = to_real(plan, d["scale"])
        if p is None:
            rows.append({**row, "status": "no_trade"})
            continue
        if "invalid" in p:
            rows.append({**row, "status": "invalid", "why": p["invalid"]})
            continue
        res = {}
        for name, pp in (("claude", p), ("mirror", mirror(p, d["p0"]))):
            for mult in (1.0, 2.0):
                m1_replay.COST_MULT = mult
                r = simulate(pp, t_dec, data)
                res[f"{name}_{int(mult)}x"] = r
        m1_replay.COST_MULT = 1.0
        c = res["claude_1x"]
        rows.append({**row, "status": c.get("status"), "side": p["side"], "order_type": p["order_type"],
                     "rr_planned": abs(p["tp"] - p["entry_ref"]) / abs(p["entry_ref"] - p["sl"]),
                     "sl_dist_usd": abs(p["entry_ref"] - p["sl"]),
                     "R": c.get("R"), "usd_001": c.get("usd_001"), "exit": c.get("exit_reason"),
                     "R_2x": res["claude_2x"].get("R"), "mirror_R": res["mirror_1x"].get("R"),
                     "mirror_status": res["mirror_1x"].get("status"), "confidence": plan.get("confidence")})
    df = pd.DataFrame(rows)
    out.mkdir(parents=True, exist_ok=True)
    df.to_csv(out / "r7_decisions.csv", index=False)
    filled = df[df["status"] == "filled"]
    R = filled["R"].astype(float)
    rep = {"decisions": len(df), "status": df["status"].value_counts().to_dict(),
           "filled": int(len(filled)), "pf": pf(R), "net_R": float(R.sum()), "avg_R": float(R.mean()) if len(R) else None,
           "win_rate": float((R > 0).mean()) if len(R) else None,
           "net_usd_001": float(filled["usd_001"].sum()) if len(filled) else None,
           "pf_2x_costs": pf(filled["R_2x"].astype(float)), "mirror_pf": pf(df["mirror_R"].dropna().astype(float))}
    by_month = filled.groupby("month")["R"].sum()
    rep["net_R_by_month"] = {k: round(float(v), 2) for k, v in by_month.items()}
    rep["top_month_share"] = (float(by_month.max() / R.sum()) if R.sum() > 0 else None)
    rep["by_slot"] = {k: {"n": int(len(g)), "pf": pf(g["R"].astype(float)), "net_R": float(g["R"].sum())}
                      for k, g in filled.groupby("hhmm")}
    rep["by_side"] = {k: {"n": int(len(g)), "pf": pf(g["R"].astype(float)), "net_R": float(g["R"].sum())}
                      for k, g in filled.groupby("side")}
    rep["by_order_type"] = {k: {"n": int(len(g)), "pf": pf(g["R"].astype(float)), "net_R": float(g["R"].sum())}
                            for k, g in filled.groupby("order_type")}
    # C_rand: each valid plan independently keeps its side or flips (geometry mirrored)
    valid = df[df["status"].isin(["filled", "not_filled"]) | df["mirror_status"].isin(["filled", "not_filled"])]
    a = valid["R"].astype(float).to_numpy()
    b = valid["mirror_R"].astype(float).to_numpy()
    rng = np.random.default_rng(SEED)
    pick = rng.random((DRAWS, len(valid))) < 0.5
    draws = np.where(pick, a, b)
    pfs = np.array([pf(x[~np.isnan(x)]) for x in draws])
    pfs = np.where(np.isnan(pfs), 0.0, pfs)
    claude_pf = rep["pf"] if not math.isnan(rep["pf"]) else 0.0
    rep["c_rand"] = {"draws": DRAWS, "pf_median": float(np.median(pfs)), "pf_p95": float(np.percentile(pfs, 95)),
                     "p_value": float(((pfs >= claude_pf).sum() + 1) / (DRAWS + 1))}
    checks = {
        "trades_ge_60": rep["filled"] >= 60,
        "pf_ge_1_2_and_net_pos": (claude_pf >= 1.2) and rep["net_R"] > 0,
        "beats_c_rand": rep["c_rand"]["p_value"] < 0.05,
        "no_month_over_half": rep["top_month_share"] is not None and rep["top_month_share"] <= 0.5,
        "pf_2x_costs_gt_1": (rep["pf_2x_costs"] or 0) > 1.0,
    }
    rep["checks"] = checks
    rep["verdict"] = "PASS: candidate for a demo forward test" if all(checks.values()) else "FAIL: R7 closed"
    (out / "r7_report.json").write_text(json.dumps(rep, indent=1, default=str))
    print(json.dumps(rep, indent=1, default=str))
    return rep


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p1 = sub.add_parser("prepare")
    p1.add_argument("--out", required=True)
    p1.add_argument("--start", default=TEST_START)
    p1.add_argument("--end", default=TEST_END)
    p2 = sub.add_parser("evaluate")
    p2.add_argument("--plans", required=True)
    p2.add_argument("--manifest", required=True)
    p2.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    if args.cmd == "prepare":
        prepare(Path(args.out), args.start, args.end)
    else:
        evaluate(Path(args.plans), Path(args.manifest), Path(args.out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
