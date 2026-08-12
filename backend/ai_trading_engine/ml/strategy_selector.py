"""
Strategy selector.

The spec requires the AI to "understand the current market condition
and determine which validated strategy is appropriate for that
situation" rather than following one fixed strategy. The hard regime
filter (each Strategy.suitable_regimes) already narrows candidates;
this module adds a *soft*, learned layer on top: for each
(strategy, regime) pair it tracks a Bayesian-smoothed historical win
rate and expectancy from the trade database, and uses that to rank
multiple candidate signals when more than one strategy fires on the
same bar, or to down-weight a strategy that is technically eligible
for a regime but has been empirically underperforming in it recently.

This is intentionally simple (no black-box model deciding strategy
eligibility) so the routing logic stays auditable — only the ranking
weight is learned, never the hard eligibility rule.
"""

from __future__ import annotations
from dataclasses import dataclass
import pandas as pd


@dataclass
class StrategyRegimeStats:
    strategy: str
    regime: str
    n_trades: int
    win_rate: float
    expectancy: float
    smoothed_score: float  # Bayesian-smoothed toward the global prior with few samples


class StrategySelector:
    def __init__(self, prior_win_rate: float = 0.5, prior_strength: int = 20):
        """prior_strength = how many 'virtual' average trades the global
        prior is worth; with few real trades in a (strategy, regime)
        bucket, the score stays close to the prior instead of swinging
        wildly on small samples."""
        self.prior_win_rate = prior_win_rate
        self.prior_strength = prior_strength
        self.stats: dict[tuple[str, str], StrategyRegimeStats] = {}

    def fit(self, trades_df: pd.DataFrame):
        df = trades_df.dropna(subset=["outcome_label", "market_regime", "strategy"])
        if len(df) == 0:
            return
        df = df.copy()
        df["is_win"] = (df["outcome_label"] == "win").astype(int)

        grouped = df.groupby(["strategy", "market_regime"]).agg(
            n_trades=("is_win", "count"),
            win_rate=("is_win", "mean"),
            expectancy=("pnl", "mean"),
        ).reset_index()

        self.stats = {}
        for _, row in grouped.iterrows():
            n = row["n_trades"]
            smoothed = (row["win_rate"] * n + self.prior_win_rate * self.prior_strength) / (n + self.prior_strength)
            key = (row["strategy"], row["market_regime"])
            self.stats[key] = StrategyRegimeStats(
                strategy=row["strategy"], regime=row["market_regime"], n_trades=int(n),
                win_rate=round(float(row["win_rate"]), 4), expectancy=round(float(row["expectancy"]), 2),
                smoothed_score=round(float(smoothed), 4),
            )

    def score(self, strategy_name: str, regime: str) -> float:
        stats = self.stats.get((strategy_name, regime))
        return stats.smoothed_score if stats else self.prior_win_rate

    def rank_signals(self, signals: list, regime: str) -> list:
        """signals: list of (Strategy, Signal) tuples that all fired on the
        same bar. Returns them sorted best-first by learned score, so the
        orchestrator can pick the top one (or blend confidence)."""
        return sorted(signals, key=lambda pair: self.score(pair[0].name, regime), reverse=True)

    def summary(self) -> pd.DataFrame:
        if not self.stats:
            return pd.DataFrame()
        return pd.DataFrame([vars(s) for s in self.stats.values()]).sort_values(
            ["regime", "smoothed_score"], ascending=[True, False]
        )
