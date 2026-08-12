from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path

from app.ai.trend_momentum_engine import ENGINE_VERSION
from app.backtesting.trend_momentum_engine import run_trend_momentum_backtest
from app.research.mt5_snapshot import get_snapshot
from app.schemas.trend_momentum import TrendMomentumBacktestRequest
from app.schemas.trend_momentum_research import (
    TrendMomentumResearchCandidate,
    TrendMomentumResearchRequest,
    TrendMomentumResearchResponse,
)


def _backend_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _run_root(run_id: str) -> Path:
    root = _backend_root() / "research_data" / "trend_momentum_runs" / run_id
    root.mkdir(parents=True, exist_ok=True)
    return root


def _candidate_score(metrics, minimum_trades: int) -> float:
    profit_factor = metrics.profit_factor or 0.0
    score = (
        metrics.net_r
        + (profit_factor - 1.0) * 10.0
        + metrics.average_r * 20.0
        - metrics.maximum_drawdown_r * 1.5
        - metrics.maximum_consecutive_losses * 0.75
    )
    if metrics.total_trades < minimum_trades:
        score -= (minimum_trades - metrics.total_trades) * 2.0
    if metrics.net_r <= 0.0:
        score -= 50.0
    return round(score, 4)


def _candidate_request(
    request: TrendMomentumResearchRequest,
    *,
    breakout_lookback: int,
    exit_mode: str,
    candle_count: int,
) -> TrendMomentumBacktestRequest:
    return TrendMomentumBacktestRequest(
        symbol=request.symbol,
        timeframe=request.timeframe,
        candle_count=candle_count,
        warmup_candles=request.warmup_candles,
        allowed_directions=request.allowed_directions,
        allowed_sessions=request.allowed_sessions,
        minimum_confidence=request.minimum_confidence,
        breakout_lookback=breakout_lookback,
        breakout_buffer_atr=request.breakout_buffer_atr,
        adx_minimum=request.adx_minimum,
        minimum_body_atr=request.minimum_body_atr,
        minimum_efficiency_ratio=request.minimum_efficiency_ratio,
        maximum_spread_atr_ratio=request.maximum_spread_atr_ratio,
        spread_points=request.spread_points,
        slippage_points=request.slippage_points,
        commission_r=request.commission_r,
        swap_r_per_candle=request.swap_r_per_candle,
        session_filter=request.session_filter,
        exit_mode=exit_mode,
        stop_atr_multiplier=request.stop_atr_multiplier,
        maximum_stop_atr=request.maximum_stop_atr,
        swing_lookback=request.swing_lookback,
        swing_buffer_atr=request.swing_buffer_atr,
        take_profit_rr=request.take_profit_rr,
        max_holding_candles=request.max_holding_candles,
        enable_break_even=request.enable_break_even,
        break_even_trigger_r=request.break_even_trigger_r,
        break_even_lock_r=request.break_even_lock_r,
        trailing_trigger_r=request.trailing_trigger_r,
        trailing_atr_multiplier=request.trailing_atr_multiplier,
        enable_trend_invalidation=request.enable_trend_invalidation,
        cooldown_candles_after_trade=request.cooldown_candles_after_trade,
        cooldown_candles_after_loss=request.cooldown_candles_after_loss,
        pause_after_consecutive_losses=request.pause_after_consecutive_losses,
        loss_streak_pause_candles=request.loss_streak_pause_candles,
    )


def run_trend_momentum_research(
    request: TrendMomentumResearchRequest,
) -> TrendMomentumResearchResponse:
    snapshot = get_snapshot(
        symbol=request.symbol,
        timeframe=request.timeframe,
        count=request.candle_count,
        snapshot_id=request.snapshot_id,
        save=request.save_snapshot,
    )
    history = snapshot.history
    if request.warmup_candles >= len(history.candles):
        raise ValueError(
            f"warmup_candles={request.warmup_candles} must be lower than "
            f"the snapshot size {len(history.candles)}."
        )

    generated = datetime.now(timezone.utc)
    run_id = (
        f"{history.symbol}-{history.timeframe}-{generated:%Y%m%d-%H%M%S}-"
        f"{snapshot.sha256[:8]}"
    )
    run_root = _run_root(run_id)
    raw_candidates: list[tuple[float, object, int, str, str]] = []

    for lookback in request.breakout_lookbacks:
        for exit_mode in request.exit_modes:
            candidate_id = f"LB{lookback}-{exit_mode}"
            candidate_request = _candidate_request(
                request,
                breakout_lookback=lookback,
                exit_mode=exit_mode,
                candle_count=len(history.candles),
            )
            result = run_trend_momentum_backtest(candidate_request, history=history)
            result_file = run_root / f"{candidate_id}.json"
            result_file.write_text(
                json.dumps(result.model_dump(mode="json"), indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            score = _candidate_score(result.metrics, request.minimum_trades)
            raw_candidates.append((score, result, lookback, exit_mode, str(result_file)))

    raw_candidates.sort(key=lambda item: item[0], reverse=True)
    candidates: list[TrendMomentumResearchCandidate] = []
    for rank, (score, result, lookback, exit_mode, result_file) in enumerate(raw_candidates, start=1):
        minimum_passed = result.metrics.total_trades >= request.minimum_trades
        eligible = minimum_passed and result.metrics.basic_metrics_passed
        candidates.append(
            TrendMomentumResearchCandidate(
                rank=rank,
                candidate_id=f"LB{lookback}-{exit_mode}",
                breakout_lookback=lookback,
                exit_mode=exit_mode,
                score=score,
                minimum_trades_passed=minimum_passed,
                eligible_for_walk_forward=eligible,
                metrics=result.metrics,
                by_direction=result.by_direction,
                by_exit_reason=result.by_exit_reason,
                by_session=result.by_session,
                result_file=result_file,
            )
        )

    warnings = [
        "Research only: no MT5 order function is called.",
        "Every candidate used the exact same frozen candle snapshot.",
        "Candidate ranking is in-sample and cannot approve demo trading.",
        "Historical spread is a configured constant approximation unless tick data is supplied later.",
        "A candidate needs at least the configured minimum trades and all safety metrics before walk-forward research.",
    ]
    warnings.extend(snapshot.warnings)
    if len(history.candles) < 50000:
        warnings.append(
            "The snapshot contains fewer than 50,000 candles; statistical coverage may remain limited."
        )

    eligible_count = sum(candidate.eligible_for_walk_forward for candidate in candidates)
    return TrendMomentumResearchResponse(
        run_id=run_id,
        symbol=history.symbol,
        timeframe=history.timeframe,
        engine_version=ENGINE_VERSION,
        snapshot_id=snapshot.snapshot_id,
        snapshot_sha256=snapshot.sha256,
        snapshot_file=str(snapshot.file_path),
        snapshot_created=snapshot.created,
        requested_candles=snapshot.requested_candles,
        candles_loaded=len(history.candles),
        first_candle_at=history.first_candle_at,
        last_candle_at=history.last_candle_at,
        combinations_tested=len(candidates),
        minimum_trades=request.minimum_trades,
        allowed_directions=request.allowed_directions,
        allowed_sessions=request.allowed_sessions,
        candidates=candidates,
        best_candidate=candidates[0] if candidates else None,
        eligible_candidates=eligible_count,
        approved_for_demo=False,
        mode="RESEARCH_ONLY",
        generated_at=generated,
        warnings=warnings,
    )
