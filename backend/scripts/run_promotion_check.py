"""Candidate model promotion pipeline: real candle history -> backtest ->
walk-forward -> Monte Carlo stress test -> promotion evaluation against
real trade/model-version data.

This is a manual (or externally-scheduled) governance tool a human runs
deliberately - it never trades, and nothing else calls it automatically.
It never touches the live decision path (ai_trading_engine.strategies via
AIEngineAdapter in the runner) or MT5 order execution; it only reads
historical candles and evaluates a candidate model version.

Usage:
    python -m scripts.run_promotion_check \
        --candidate-version-id candidate-v3 \
        --symbol XAUUSD --timeframe H1 --strategy trend_following

The module is split into two layers so the actual decision logic (backtest
-> walk-forward -> Monte Carlo -> promotion) can be tested with synthetic
data, independent of the one MT5-dependent call (fetch_and_run_backtest_pipeline):
that function needs a real MT5 terminal connection this environment cannot
provide, so it is not covered by this repo's own test suite - everything
downstream of it is.
"""
from __future__ import annotations

import argparse
import asyncio
import sys

import pandas as pd

from ai_trading_engine.backtest.engine import BacktestConfig, BacktestEngine
from ai_trading_engine.backtest.metrics import PerformanceReport, compute_performance
from ai_trading_engine.backtest.monte_carlo import (
    MonteCarloConfig,
    MonteCarloReport,
    run_monte_carlo,
)
from ai_trading_engine.backtest.walk_forward import WalkForwardReport, walk_forward_validate
from ai_trading_engine.strategies import STRATEGY_REGISTRY
from ai_trading_engine.strategies.base import Strategy

from app.database.session import AsyncSessionLocal
from app.services.ai_engine_adapter import AIEngineAdapter
from app.services.mt5_history_service import read_historical_candles
from ai_trading_engine.ml.promotion_gate import PromotionCriteria, PromotionResult
from app.services.promotion_service import evaluate_candidate_for_promotion


def build_strategy(name: str) -> Strategy:
    strategy_class = STRATEGY_REGISTRY.get(name)
    if strategy_class is None:
        available = ", ".join(sorted(STRATEGY_REGISTRY.keys()))
        raise ValueError(f"Unknown strategy '{name}'. Available: {available}")
    return strategy_class()


def run_backtest_pipeline(
    df: pd.DataFrame,
    *,
    strategy: Strategy,
    symbol: str,
    backtest_cfg: BacktestConfig | None = None,
    n_walk_forward_windows: int = 6,
    monte_carlo_cfg: MonteCarloConfig | None = None,
) -> tuple[PerformanceReport, list[WalkForwardReport], MonteCarloReport]:
    """Pure pipeline: given candles already in a DataFrame, run backtest,
    walk-forward validation, and a Monte Carlo stress test. No MT5, no DB -
    safe to call directly with synthetic data in tests.
    """
    cfg = backtest_cfg or BacktestConfig()
    engine = BacktestEngine(cfg)
    result = engine.run(df, strategy, symbol)
    backtest_report = compute_performance(result["trades"], result["equity_curve"])

    walk_forward_report = walk_forward_validate(
        df, strategy, symbol, n_windows=n_walk_forward_windows, backtest_cfg=cfg
    )

    monte_carlo_report = run_monte_carlo(
        result["trades"],
        cfg.initial_balance,
        scenario_name=f"{symbol}_{strategy.name}",
        cfg=monte_carlo_cfg,
    )

    return backtest_report, [walk_forward_report], monte_carlo_report


def fetch_and_run_backtest_pipeline(
    *,
    symbol: str,
    timeframe: str,
    strategy_name: str,
    candle_count: int = 5000,
    **pipeline_kwargs,
) -> tuple[PerformanceReport, list[WalkForwardReport], MonteCarloReport]:
    """Thin MT5-dependent wrapper around run_backtest_pipeline. Requires a
    real MT5 terminal connection - not exercised by this repo's tests.
    """
    batch = read_historical_candles(symbol=symbol, timeframe=timeframe, count=candle_count)
    df = AIEngineAdapter.candles_to_dataframe(batch.candles)
    strategy = build_strategy(strategy_name)
    return run_backtest_pipeline(df, strategy=strategy, symbol=symbol, **pipeline_kwargs)


async def run_promotion_check(
    *,
    candidate_version_id: str,
    backtest_report: PerformanceReport,
    walk_forward_reports: list[WalkForwardReport],
    monte_carlo_report: MonteCarloReport,
    criteria: PromotionCriteria | None = None,
) -> PromotionResult | None:
    """Async orchestration given already-computed reports. Testable without
    MT5 or real candle data - see test_run_promotion_check.py.

    Monte Carlo is a pre-flight gate here, not inside PromotionGate itself
    (PromotionGate's evaluate() signature predates the Monte Carlo module
    and does not accept one): a failing stress test blocks promotion
    before the candidate/demo-evidence gates even run.
    """
    if not monte_carlo_report.passed:
        print(
            "Monte Carlo stress test failed - refusing to evaluate for "
            f"promotion. Reasons: {'; '.join(monte_carlo_report.reasons)}"
        )
        return None

    async with AsyncSessionLocal() as db:
        result = await evaluate_candidate_for_promotion(
            db,
            candidate_version_id=candidate_version_id,
            backtest_report=backtest_report,
            walk_forward_reports=walk_forward_reports,
            criteria=criteria,
        )
        await db.commit()

    return result


def _print_report(
    *,
    backtest_report: PerformanceReport,
    walk_forward_reports: list[WalkForwardReport],
    monte_carlo_report: MonteCarloReport,
) -> None:
    print(
        f"Backtest     : {backtest_report.n_trades} trades, "
        f"win_rate={backtest_report.win_rate:.1%}, "
        f"profit_factor={backtest_report.profit_factor:.2f}, "
        f"sharpe={backtest_report.sharpe_ratio:.2f}, "
        f"max_dd={backtest_report.max_drawdown_pct:.1f}%"
    )
    wf = walk_forward_reports[0]
    print(
        f"Walk-forward : passed={wf.passed}, "
        f"OOS pass rate={wf.oos_pass_rate:.0%}, "
        f"avg Sharpe decay={wf.avg_sharpe_decay:.0%}"
    )
    print(
        f"Monte Carlo  : passed={monte_carlo_report.passed}, "
        f"risk_of_ruin={monte_carlo_report.risk_of_ruin_pct:.1f}%, "
        f"p50/p99 drawdown={monte_carlo_report.max_drawdown_pct_p50:.1f}%/"
        f"{monte_carlo_report.max_drawdown_pct_p99:.1f}%"
    )


async def main_async(args: argparse.Namespace) -> PromotionResult | None:
    backtest_report, walk_forward_reports, monte_carlo_report = fetch_and_run_backtest_pipeline(
        symbol=args.symbol,
        timeframe=args.timeframe,
        strategy_name=args.strategy,
        candle_count=args.candle_count,
        n_walk_forward_windows=args.walk_forward_windows,
    )

    _print_report(
        backtest_report=backtest_report,
        walk_forward_reports=walk_forward_reports,
        monte_carlo_report=monte_carlo_report,
    )

    result = await run_promotion_check(
        candidate_version_id=args.candidate_version_id,
        backtest_report=backtest_report,
        walk_forward_reports=walk_forward_reports,
        monte_carlo_report=monte_carlo_report,
    )

    if result is None:
        return None

    print(f"\nPromotion decision: {'APPROVED' if result.approved else 'REJECTED'}")
    for stage, passed in result.stage_results.items():
        print(f"  {stage}: {'PASS' if passed else 'FAIL'}")
    if result.reasons:
        print("Reasons:")
        for reason in result.reasons:
            print(f"  - {reason}")

    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate-version-id", required=True)
    parser.add_argument("--symbol", required=True)
    parser.add_argument("--timeframe", default="H1")
    parser.add_argument(
        "--strategy", required=True, choices=sorted(STRATEGY_REGISTRY.keys())
    )
    parser.add_argument("--candle-count", type=int, default=5000)
    parser.add_argument("--walk-forward-windows", type=int, default=6)
    args = parser.parse_args()

    result = asyncio.run(main_async(args))
    sys.exit(0 if result is not None and result.approved else 1)


if __name__ == "__main__":
    main()
