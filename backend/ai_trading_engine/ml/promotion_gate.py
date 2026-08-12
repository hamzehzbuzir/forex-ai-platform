"""Governance gate for candidate -> production promotion.

A candidate is evaluated only on evidence tagged with *its own* model_version.
This prevents demo/backtest history from older candidates being accidentally
counted as proof for a new model.
"""
from __future__ import annotations
from dataclasses import dataclass, field
import json
import pandas as pd

from ai_trading_engine.backtest.metrics import PerformanceReport, compute_performance
from ai_trading_engine.backtest.walk_forward import WalkForwardReport


@dataclass
class PromotionCriteria:
    min_backtest_trades: int = 100
    min_oos_pass_rate: float = 0.60
    min_demo_trades: int = 30
    min_demo_days: int = 14
    min_demo_win_rate: float = 0.35
    min_demo_profit_factor: float = 1.10
    min_cv_auc: float = 0.52
    max_cv_brier: float = 0.30
    require_beat_production_expectancy: bool = True
    max_regression_tolerance_pct: float = 5.0


@dataclass
class PromotionResult:
    approved: bool
    stage_results: dict = field(default_factory=dict)
    reasons: list = field(default_factory=list)


class PromotionGate:
    def __init__(self, store, criteria: PromotionCriteria | None = None):
        self.store = store
        self.criteria = criteria or PromotionCriteria()

    def evaluate(
        self,
        candidate_version_id: str,
        backtest_report: PerformanceReport,
        walk_forward_reports: list[WalkForwardReport],
    ) -> PromotionResult:
        c = self.criteria
        stage_results: dict[str, bool] = {}
        reasons: list[str] = []

        # 0) Candidate ML validation quality from chronological CV.
        model_info = self.store.get_model_version_info(candidate_version_id)
        ml_pass = False
        if not model_info:
            reasons.append(f"Candidate model version '{candidate_version_id}' is not registered")
        else:
            try:
                report = json.loads(model_info.get("validation_report_json") or "{}")
            except Exception:
                report = {}
            auc = float(report.get("cv_auc_mean", 0.0) or 0.0)
            brier = float(report.get("cv_brier_mean", 1.0) or 1.0)
            ml_pass = auc >= c.min_cv_auc and brier <= c.max_cv_brier
            if auc < c.min_cv_auc:
                reasons.append(f"Candidate CV AUC {auc:.3f} below minimum {c.min_cv_auc:.3f}")
            if brier > c.max_cv_brier:
                reasons.append(f"Candidate CV Brier {brier:.3f} above maximum {c.max_cv_brier:.3f}")
        stage_results["ml_validation"] = ml_pass

        # 1) Backtest.
        bt_threshold_pass, bt_reasons = backtest_report.passes_thresholds()
        bt_pass = backtest_report.n_trades >= c.min_backtest_trades and bt_threshold_pass
        stage_results["backtest"] = bt_pass
        if not bt_pass:
            local = list(bt_reasons)
            if backtest_report.n_trades < c.min_backtest_trades:
                local.append(f"trades {backtest_report.n_trades} < {c.min_backtest_trades}")
            reasons.append("Failed backtest stage: " + "; ".join(local or ["threshold failure"]))

        # 2) Walk-forward/OOS.
        if not walk_forward_reports:
            wf_pass = False
            reasons.append("No walk-forward validation reports supplied")
        else:
            wf_pass = all(r.passed and r.oos_pass_rate >= c.min_oos_pass_rate for r in walk_forward_reports)
            if not wf_pass:
                for r in walk_forward_reports:
                    if not r.passed or r.oos_pass_rate < c.min_oos_pass_rate:
                        reasons.append(
                            f"Walk-forward failed for {r.strategy_name}/{r.symbol}: "
                            f"OOS pass={r.oos_pass_rate:.0%}; {'; '.join(r.reasons)}"
                        )
        stage_results["walk_forward"] = wf_pass

        # 3) Candidate-isolated demo evidence.
        demo_trades = self.store.fetch_trades_df(source="demo", model_version=candidate_version_id)
        demo_completed = demo_trades.dropna(subset=["outcome_label"]) if len(demo_trades) else demo_trades
        demo_pass, demo_reason = self._check_demo(demo_completed)
        stage_results["demo_trading"] = demo_pass
        if not demo_pass:
            reasons.append(demo_reason)

        # 4) Candidate-isolated comparison to the actual live model.
        comparison_pass, comparison_reason = self._compare_to_production(demo_completed)
        stage_results["beats_production"] = comparison_pass
        if not comparison_pass:
            reasons.append(comparison_reason)

        approved = bool(stage_results) and all(stage_results.values())
        if approved:
            self.store.register_model_version(
                version_id=candidate_version_id,
                trained_on_n_trades=int(model_info.get("trained_on_n_trades") or backtest_report.n_trades),
                validation_report={
                    "cv_auc_mean": json.loads(model_info.get("validation_report_json") or "{}").get("cv_auc_mean"),
                    "cv_brier_mean": json.loads(model_info.get("validation_report_json") or "{}").get("cv_brier_mean"),
                    "stage_results": stage_results,
                    "backtest": backtest_report.to_dict(),
                },
                notes="PASSED full promotion pipeline",
                feature_schema_version=model_info.get("feature_schema_version"),
                artifact_path=model_info.get("artifact_path"),
                status="candidate",
            )
            self.store.promote_model_version(candidate_version_id)
        else:
            # Keep history/audit trail; the artifact is not silently deleted.
            if model_info:
                self.store.reject_model_version(candidate_version_id, notes="; ".join(reasons)[:4000])

        return PromotionResult(approved=approved, stage_results=stage_results, reasons=reasons)

    def _check_demo(self, demo_completed: pd.DataFrame) -> tuple[bool, str]:
        c = self.criteria
        if len(demo_completed) < c.min_demo_trades:
            return False, f"Only {len(demo_completed)} demo trades for this candidate (need {c.min_demo_trades})"
        span_days = (
            pd.to_datetime(demo_completed["entry_time"], utc=True).max()
            - pd.to_datetime(demo_completed["entry_time"], utc=True).min()
        ).days
        if span_days < c.min_demo_days:
            return False, f"Candidate demo evidence spans {span_days} days (need {c.min_demo_days})"

        pnl = pd.to_numeric(demo_completed["pnl"], errors="coerce").fillna(0.0)
        equity = pd.Series(pnl.cumsum().values + 10_000.0)
        report = compute_performance(demo_completed.assign(pnl=pnl), equity)
        if report.win_rate < c.min_demo_win_rate:
            return False, f"Demo win rate {report.win_rate:.0%} below floor {c.min_demo_win_rate:.0%}"
        if report.profit_factor < c.min_demo_profit_factor:
            return False, f"Demo profit factor {report.profit_factor:.2f} below {c.min_demo_profit_factor:.2f}"
        return True, "Candidate demo evidence sufficient"

    def _compare_to_production(self, demo_completed: pd.DataFrame) -> tuple[bool, str]:
        c = self.criteria
        if not c.require_beat_production_expectancy:
            return True, "Production comparison disabled by policy"
        live_version = self.store.get_live_model_version()
        if live_version is None:
            return True, "No production model exists — first promotion"

        production = self.store.fetch_trades_df(source="live", model_version=live_version)
        production = production.dropna(subset=["outcome_label"]) if len(production) else production
        if len(production) == 0 or len(demo_completed) == 0:
            return True, "Insufficient live history; candidate demo gates remain mandatory"

        prod_expectancy = pd.to_numeric(production["pnl"], errors="coerce").dropna().mean()
        cand_expectancy = pd.to_numeric(demo_completed["pnl"], errors="coerce").dropna().mean()
        if pd.isna(prod_expectancy) or pd.isna(cand_expectancy):
            return False, "Could not calculate candidate/production expectancy"

        threshold = prod_expectancy * (1 - c.max_regression_tolerance_pct / 100.0) if prod_expectancy > 0 else prod_expectancy
        if cand_expectancy < threshold:
            return False, (
                f"Candidate expectancy ({cand_expectancy:.2f}) below production ({prod_expectancy:.2f}) "
                f"outside {c.max_regression_tolerance_pct:.1f}% tolerance"
            )
        return True, f"Candidate expectancy ({cand_expectancy:.2f}) is acceptable vs production ({prod_expectancy:.2f})"
