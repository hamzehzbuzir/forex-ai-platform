"""Observation-only cold-start confidence for the live demo runner.

WHY THIS EXISTS
---------------
The live runner path (AIEngineAdapter.analyze_selected_strategy) never
produced a confidence value at all - it left ``model_confidence`` and
``final_confidence`` as None, so every AITradeDecision row was written
with empty confidence columns. The only code that computed confidence
(evaluate_demo_cold_start_preflight) spins up a full DecisionEngine with
its OWN RiskManager whose limits differ from the runner's real, dynamic
per-account limits - calling it from the runner would produce misleading
approve/reject results that contradict the runner's actual risk rules.

So this module extracts just the confidence arithmetic, with no risk
engine, no order path, and no ability to block a trade.

THE FORMULA
-----------
Identical to DecisionEngine._score_confidence when no trained ML model is
loaded (confidence_model is None):

    confidence = 0.5 * strategy_raw_score + 0.5 * selector_score

``selector_score`` is StrategySelector's Bayesian-smoothed historical win
rate for that exact (strategy, market_regime) pair. With no history it
falls back to the 0.50 prior, which makes the formula collapse to
``0.5 * raw_score + 0.25`` - the documented cold-start behaviour.

IMPORTANT - THIS IS OBSERVATION ONLY
------------------------------------
Nothing here gates, filters, rejects, or resizes a trade. It computes a
number and hands it back for storage so that, once enough real closed
trades exist, we can evaluate whether the confidence signal actually
separates winners from losers BEFORE deciding to trust it. Turning it
into a gate is a separate, deliberate change.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select

from app.models.ai_learning_sample import AILearningSample
from app.models.ai_trade_decision import AITradeDecision

CONFIDENCE_TYPE = "RULE_BASED_COLD_START_OBSERVED"
MODEL_VERSION = "rule_based_cold_start_observed_v1"

# Matches StrategySelector's defaults so the observed confidence lines up
# with what the decision engine would have produced.
PRIOR_WIN_RATE = 0.50
PRIOR_STRENGTH = 20

# History is re-read at most this often. Strategy win rates move on the
# timescale of many trades, not seconds, so a short cache keeps the
# per-candle scan cheap without going meaningfully stale.
HISTORY_CACHE_SECONDS = 300.0


@dataclass(frozen=True)
class StrategyRegimePerformance:
    strategy: str
    regime: str
    trades: int
    wins: int

    @property
    def raw_win_rate(self) -> float:
        if self.trades <= 0:
            return PRIOR_WIN_RATE
        return self.wins / self.trades

    @property
    def smoothed_score(self) -> float:
        """Bayesian-smoothed win rate.

        With few trades this stays near the prior instead of swinging to
        0.0 or 1.0 on a two-trade sample.
        """
        return (
            self.raw_win_rate * self.trades
            + PRIOR_WIN_RATE * PRIOR_STRENGTH
        ) / (self.trades + PRIOR_STRENGTH)


_history_cache: dict[tuple[str, str], StrategyRegimePerformance] = {}
_history_loaded_at: float = 0.0


def _clamp_unit(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


async def load_strategy_regime_history(
    db,
    *,
    force: bool = False,
) -> dict[tuple[str, str], StrategyRegimePerformance]:
    """Aggregate closed-trade outcomes per (strategy, market_regime).

    Reads AILearningSample joined to its AITradeDecision (the decision
    carries the strategy and the market regime observed before entry).
    Read-only.
    """

    global _history_cache, _history_loaded_at

    now = time.monotonic()

    if (
        not force
        and _history_loaded_at > 0.0
        and (now - _history_loaded_at) < HISTORY_CACHE_SECONDS
    ):
        return _history_cache

    result = await db.execute(
        select(
            AITradeDecision.strategy,
            AITradeDecision.market_regime,
            AILearningSample.result,
        ).join(
            AILearningSample,
            AILearningSample.decision_id == AITradeDecision.id,
        )
    )

    totals: dict[tuple[str, str], list[int]] = {}

    for strategy, regime, outcome in result.all():
        if not strategy:
            continue

        key = (
            str(strategy),
            str(regime or "unknown"),
        )

        bucket = totals.setdefault(key, [0, 0])
        bucket[0] += 1

        if str(outcome or "").strip().upper() == "WIN":
            bucket[1] += 1

    _history_cache = {
        key: StrategyRegimePerformance(
            strategy=key[0],
            regime=key[1],
            trades=trades,
            wins=wins,
        )
        for key, (trades, wins) in totals.items()
    }

    _history_loaded_at = now

    return _history_cache


def selector_score(
    history: dict[tuple[str, str], StrategyRegimePerformance],
    *,
    strategy: str,
    regime: str,
) -> float:
    """Historical score for this strategy in this regime, or the prior."""

    performance = history.get(
        (
            str(strategy),
            str(regime or "unknown"),
        )
    )

    if performance is None:
        return PRIOR_WIN_RATE

    return performance.smoothed_score


def cold_start_confidence(
    *,
    strategy_raw_score: float | None,
    strategy: str,
    regime: str,
    history: dict[tuple[str, str], StrategyRegimePerformance] | None = None,
) -> dict[str, Any] | None:
    """Compute observation-only confidence, or None if not computable.

    Returning None (rather than a fabricated default) keeps "we could not
    score this" clearly distinguishable in the data from "we scored this
    low" - the two mean very different things when we later evaluate
    whether confidence is predictive.
    """

    if strategy_raw_score is None:
        return None

    try:
        raw_score = _clamp_unit(strategy_raw_score)
    except (TypeError, ValueError):
        return None

    history = history if history is not None else {}

    score = selector_score(
        history,
        strategy=strategy,
        regime=regime,
    )

    performance = history.get(
        (
            str(strategy),
            str(regime or "unknown"),
        )
    )

    confidence = round(
        0.5 * raw_score + 0.5 * score,
        4,
    )

    return {
        "confidence_type": CONFIDENCE_TYPE,
        "model_version": MODEL_VERSION,
        # No trained ML model is involved; model_confidence is the
        # historical-performance half of the blend, kept separate from
        # the raw strategy score so the two can be analysed apart later.
        "model_confidence": round(score, 4),
        "final_confidence": confidence,
        "observed_only": True,
        "history_trades": (
            performance.trades if performance is not None else 0
        ),
    }
