"""
Post-trade analyzer.

Runs automatically whenever a trade closes. It does not use ML — it's
a rule-based diagnostic pass that produces structured, human-readable
answers to the questions in the spec (was the entry too early, was
volatility too high, did the session matter, etc). This structured
output becomes training features for the ML layer (ml/trainer.py) and
is stored in trades.post_trade_analysis_json.
"""

from __future__ import annotations
from dataclasses import dataclass, asdict
from typing import Optional
import pandas as pd

from ai_trading_engine.indicators.technical import atr, adx


@dataclass
class PostTradeAnalysis:
    outcome: str                      # 'win' | 'loss' | 'breakeven'
    win_or_loss_reason: str
    entry_timing_assessment: str      # 'well-timed' | 'early' | 'late' | 'unclear'
    market_condition_at_entry: str    # 'trending' | 'ranging' | 'volatile' | 'quiet'
    strategy_suitability: str         # 'suitable' | 'questionable' | 'mismatched'
    stop_loss_assessment: str
    take_profit_assessment: str
    volatility_assessment: str
    session_impact: Optional[str]
    mae_pips: float                   # max adverse excursion before close
    mfe_pips: float                   # max favorable excursion before close
    holding_period_bars: int
    notes: list

    def to_dict(self):
        return asdict(self)


def _mae_mfe(direction: str, entry_price: float, path_df: pd.DataFrame, pip_size: float):
    if direction == "long":
        mae = (entry_price - path_df["low"].min()) / pip_size
        mfe = (path_df["high"].max() - entry_price) / pip_size
    else:
        mae = (path_df["high"].max() - entry_price) / pip_size
        mfe = (entry_price - path_df["low"].min()) / pip_size
    return max(mae, 0.0), max(mfe, 0.0)


def analyze_trade(trade: dict, price_path: pd.DataFrame, regime_at_entry: str,
                   suitable_regimes: tuple[str, ...], pip_size: float = 0.0001) -> PostTradeAnalysis:
    """
    trade: dict with entry/exit price, sl, tp, direction, pnl, entry_time, exit_time, session
    price_path: OHLC bars strictly between entry and exit (inclusive), used
                to compute MAE/MFE and to sanity-check timing
    regime_at_entry: the market regime the classifier assigned at entry time
    suitable_regimes: the strategy's own declared suitable regimes
    """
    notes = []
    pnl = trade["pnl"]
    outcome = "win" if pnl > 0 else ("loss" if pnl < 0 else "breakeven")

    mae, mfe = _mae_mfe(trade["direction"], trade["entry_price"], price_path, pip_size)
    stop_pips = abs(trade["entry_price"] - trade["stop_loss"]) / pip_size
    target_pips = abs(trade["take_profit"] - trade["entry_price"]) / pip_size

    # --- entry timing ---
    # If price moved heavily against the trade before ever going in its
    # favor (high MAE relative to stop, low MFE early on), entry was
    # likely late (chasing) or the level was misjudged.
    if mfe < stop_pips * 0.15 and mae > stop_pips * 0.5:
        entry_timing = "late"
        notes.append("Price moved against the position almost immediately with little favorable "
                      "excursion first — consistent with a late/chased entry.")
    elif mae < stop_pips * 0.2 and outcome == "win":
        entry_timing = "well-timed"
    elif mae > stop_pips * 0.7 and outcome == "win":
        entry_timing = "early"
        notes.append("Trade recovered from a large adverse excursion before hitting target — "
                      "entry may have been early relative to the actual turning point.")
    else:
        entry_timing = "unclear"

    # --- strategy suitability for the regime that was actually present ---
    if regime_at_entry in suitable_regimes:
        suitability = "suitable"
    else:
        suitability = "mismatched"
        notes.append(f"Strategy is designed for {suitable_regimes} regimes but market was "
                      f"classified as '{regime_at_entry}' at entry — regime mismatch likely "
                      f"contributed to the outcome.")

    # --- stop-loss assessment ---
    if outcome == "loss" and mae < stop_pips * 1.05:
        # got stopped almost exactly at the stop with little overshoot -> stop itself was reasonable,
        # the read on direction was simply wrong
        sl_assessment = "Stop was hit cleanly near its level; the directional read was wrong rather than the stop being mis-placed."
    elif outcome == "loss" and mfe > stop_pips * 0.6:
        sl_assessment = "Trade was in profit by more than half the risk before reversing to a loss — consider trailing stops or partial take-profit for this setup type."
        notes.append("Significant unrealized profit was given back before the stop was hit.")
    elif outcome == "win" and mae > stop_pips * 0.8:
        sl_assessment = "Stop was nearly hit before the trade recovered — stop placement was tight relative to actual volatility."
        notes.append("Stop-loss was very close to being triggered on a trade that ultimately won; consider a wider ATR multiple.")
    else:
        sl_assessment = "Stop-loss placement appears reasonable relative to price action during the trade."

    # --- take-profit assessment ---
    if outcome == "win":
        tp_assessment = "Take-profit was realistic and reached; risk/reward as planned was realized."
    elif mfe >= target_pips * 0.8:
        tp_assessment = "Price came within 20% of the target before reversing — target may have been slightly too ambitious for the prevailing volatility."
        notes.append("Trade nearly reached take-profit before failing — consider a marginally closer target for this strategy/regime combination.")
    else:
        tp_assessment = "Price never approached the target; take-profit distance was not the limiting factor in this loss."

    # --- volatility assessment ---
    atr_val = float(atr(price_path, min(14, max(2, len(price_path) - 1))).iloc[-1]) if len(price_path) > 3 else None
    if atr_val and stop_pips > 0:
        atr_pips = atr_val / pip_size
        if atr_pips > stop_pips * 1.5:
            vol_assessment = "Realized volatility during the trade was much higher than the stop distance implied — high-volatility regime likely increased noise-driven stop-outs."
        elif atr_pips < stop_pips * 0.4:
            vol_assessment = "Realized volatility was low relative to the stop distance — the setup may have been too conservative for a quiet market, slowing time-to-target."
        else:
            vol_assessment = "Realized volatility was in line with the stop/target sizing for this trade."
    else:
        vol_assessment = "Insufficient intrabar data to assess realized volatility."

    session_impact = None
    if trade.get("session") in ("sydney_tokyo",) and outcome == "loss":
        session_impact = "Trade was taken during the lower-liquidity Sydney/Tokyo session, which can produce wider spreads and choppier price action than London/NY."
        notes.append(session_impact)

    win_loss_reason = _summarize_reason(outcome, entry_timing, suitability, sl_assessment, vol_assessment)

    return PostTradeAnalysis(
        outcome=outcome, win_or_loss_reason=win_loss_reason, entry_timing_assessment=entry_timing,
        market_condition_at_entry=regime_at_entry, strategy_suitability=suitability,
        stop_loss_assessment=sl_assessment, take_profit_assessment=tp_assessment,
        volatility_assessment=vol_assessment, session_impact=session_impact,
        mae_pips=round(mae, 1), mfe_pips=round(mfe, 1),
        holding_period_bars=len(price_path), notes=notes,
    )


def _summarize_reason(outcome, entry_timing, suitability, sl_assessment, vol_assessment) -> str:
    if outcome == "win":
        base = "Trade won because price moved in the predicted direction and reached target."
    elif outcome == "loss":
        base = "Trade lost because price moved against the position and hit the stop."
    else:
        base = "Trade closed at breakeven."

    modifiers = []
    if suitability == "mismatched":
        modifiers.append("the strategy was applied outside its intended market regime")
    if entry_timing in ("late", "early"):
        modifiers.append(f"entry timing was assessed as {entry_timing}")
    if "high-volatility" in vol_assessment:
        modifiers.append("volatility was unusually high for the stop sizing used")

    if modifiers:
        base += " Contributing factors: " + "; ".join(modifiers) + "."
    return base
