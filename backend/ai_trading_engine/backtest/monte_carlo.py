"""Monte Carlo stress testing for backtest trade sequences.

A single backtest run gives one equity path for one particular trade
ordering. Monte Carlo resampling answers a different question: how much
does the *sequence* of wins/losses matter, and what is the plausible range
of drawdown / ruin outcomes if the same edge (same set of trade PnLs) had
played out in a different order, or under worse spread/slippage conditions?
"""
from __future__ import annotations
from dataclasses import dataclass, asdict
import numpy as np
import pandas as pd

from ai_trading_engine.backtest.engine import BacktestEngine, BacktestConfig
from ai_trading_engine.strategies.base import Strategy


@dataclass
class MonteCarloConfig:
    n_simulations: int = 1000
    resample_with_replacement: bool = True
    ruin_threshold_pct: float = 50.0
    random_seed: int | None = None


@dataclass
class StressScenario:
    name: str
    spread_multiplier: float = 1.0
    slippage_multiplier: float = 1.0


@dataclass
class MonteCarloReport:
    scenario: str
    n_trades: int
    n_simulations: int
    max_drawdown_pct_p50: float
    max_drawdown_pct_p95: float
    max_drawdown_pct_p99: float
    final_balance_p5: float
    final_balance_p50: float
    final_balance_p95: float
    risk_of_ruin_pct: float
    passed: bool
    reasons: list[str]

    def to_dict(self):
        return asdict(self)


def _simulate_paths(
    pnls: np.ndarray, initial_balance: float, cfg: MonteCarloConfig
) -> tuple[np.ndarray, np.ndarray]:
    """Vectorized resampling: returns (max_drawdown_pct, final_balance) per simulation."""
    rng = np.random.default_rng(cfg.random_seed)
    n_trades = len(pnls)

    if cfg.resample_with_replacement:
        idx = rng.integers(0, n_trades, size=(cfg.n_simulations, n_trades))
    else:
        # permutation() has no batched form, so build the order matrix row by row.
        idx = np.array([rng.permutation(n_trades) for _ in range(cfg.n_simulations)])

    sampled = pnls[idx]
    equity = initial_balance + np.cumsum(sampled, axis=1)
    paths = np.concatenate(
        [np.full((cfg.n_simulations, 1), initial_balance), equity], axis=1
    )
    running_max = np.maximum.accumulate(paths, axis=1)
    drawdown = (paths - running_max) / running_max
    max_dds = np.abs(drawdown.min(axis=1)) * 100
    finals = paths[:, -1]
    return max_dds, finals


def run_monte_carlo(
    trades: pd.DataFrame,
    initial_balance: float,
    scenario_name: str = "base",
    cfg: MonteCarloConfig | None = None,
    min_survival_pct: float = 95.0,
    max_p99_drawdown_pct: float = 40.0,
) -> MonteCarloReport:
    cfg = cfg or MonteCarloConfig()
    if trades is None or len(trades) == 0:
        return MonteCarloReport(
            scenario_name, 0, cfg.n_simulations, 0.0, 0.0, 0.0,
            initial_balance, initial_balance, initial_balance,
            100.0, False, ["no trades to simulate"],
        )

    pnls = pd.to_numeric(trades["pnl"], errors="coerce").fillna(0.0).to_numpy()
    max_dds, finals = _simulate_paths(pnls, initial_balance, cfg)

    ruin_balance = initial_balance * (1 - cfg.ruin_threshold_pct / 100.0)
    risk_of_ruin_pct = float((finals <= ruin_balance).mean() * 100)

    report = MonteCarloReport(
        scenario=scenario_name,
        n_trades=len(pnls),
        n_simulations=cfg.n_simulations,
        max_drawdown_pct_p50=round(float(np.percentile(max_dds, 50)), 2),
        max_drawdown_pct_p95=round(float(np.percentile(max_dds, 95)), 2),
        max_drawdown_pct_p99=round(float(np.percentile(max_dds, 99)), 2),
        final_balance_p5=round(float(np.percentile(finals, 5)), 2),
        final_balance_p50=round(float(np.percentile(finals, 50)), 2),
        final_balance_p95=round(float(np.percentile(finals, 95)), 2),
        risk_of_ruin_pct=round(risk_of_ruin_pct, 2),
        passed=True,
        reasons=[],
    )

    survival_pct = 100.0 - risk_of_ruin_pct
    if survival_pct < min_survival_pct:
        report.passed = False
        report.reasons.append(
            f"risk of ruin too high ({risk_of_ruin_pct:.1f}% of simulated paths hit "
            f"a {cfg.ruin_threshold_pct:.0f}% drawdown)"
        )
    if report.max_drawdown_pct_p99 > max_p99_drawdown_pct:
        report.passed = False
        report.reasons.append(
            f"p99 drawdown {report.max_drawdown_pct_p99:.1f}% exceeds {max_p99_drawdown_pct:.1f}%"
        )
    return report


def stress_test_scenarios(
    df: pd.DataFrame,
    strategy: Strategy,
    symbol: str,
    base_cfg: BacktestConfig,
    scenarios: list[StressScenario] | None = None,
    mc_cfg: MonteCarloConfig | None = None,
) -> dict[str, MonteCarloReport]:
    """Re-run the backtest under each cost scenario, then Monte Carlo-resample
    each scenario's resulting trade sequence into a drawdown/ruin distribution.
    """
    scenarios = scenarios or [
        StressScenario("base", 1.0, 1.0),
        StressScenario("spread_x2", 2.0, 1.0),
        StressScenario("slippage_x3", 1.0, 3.0),
        StressScenario("spread_x2_slippage_x3", 2.0, 3.0),
    ]
    reports: dict[str, MonteCarloReport] = {}
    for scenario in scenarios:
        cfg = BacktestConfig(
            **{
                **base_cfg.__dict__,
                "spread_pips": base_cfg.spread_pips * scenario.spread_multiplier,
                "slippage_pips": base_cfg.slippage_pips * scenario.slippage_multiplier,
            }
        )
        result = BacktestEngine(cfg).run(df, strategy, symbol)
        reports[scenario.name] = run_monte_carlo(
            result["trades"], cfg.initial_balance, scenario_name=scenario.name, cfg=mc_cfg,
        )
    return reports
