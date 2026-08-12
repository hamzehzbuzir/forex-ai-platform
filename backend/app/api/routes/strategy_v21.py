import asyncio

from fastapi import APIRouter, HTTPException, Query, status

from app.ai.decision_engine_v21 import analyze_market_v21
from app.api.deps import CurrentUser
from app.backtesting.v21_engine import run_mt5_backtest_v21
from app.schemas.ai_analysis import AIAnalysisRequest
from app.schemas.strategy_v21 import (
    SessionFilterV21,
    StrategyV21AnalysisResponse,
    StrategyV21BacktestRequest,
    StrategyV21BacktestResponse,
)
from app.services.mt5_history_service import MT5HistoryError
from app.services.mt5_multi_timeframe import (
    MT5MultiTimeframeError,
    read_multi_timeframe_candles,
)

router = APIRouter(tags=["Strategy Engine V2.1"])


@router.get(
    "/ai/mt5-analysis-v21",
    response_model=StrategyV21AnalysisResponse,
    summary="Analyze a real MT5 symbol with strict V2.1 multi-timeframe rules",
)
async def mt5_analysis_v21(
    _current_user: CurrentUser,
    symbol: str = Query(default="EURUSD", min_length=3, max_length=30),
    timeframe: str = Query(default="M15", min_length=2, max_length=5),
    minimum_confidence: float = Query(default=72.0, ge=50.0, le=95.0),
    candle_count: int = Query(default=300, ge=120, le=500),
    context_count: int = Query(default=160, ge=30, le=500),
    session_filter: SessionFilterV21 = Query(default="AUTO"),
    maximum_spread_points: float | None = Query(default=None, ge=0.0),
) -> StrategyV21AnalysisResponse:
    try:
        batch = await asyncio.to_thread(
            read_multi_timeframe_candles,
            symbol=symbol,
            timeframe=timeframe,
            primary_count=candle_count,
            context_count=context_count,
        )
        payload = AIAnalysisRequest(
            symbol=batch.symbol,
            timeframe=batch.timeframe,
            candles=batch.candles,
            context_candles=batch.context_candles,
            point_size=batch.point,
            spread_points=batch.spread_points,
            maximum_spread_points=maximum_spread_points,
            minimum_confidence=minimum_confidence,
            session_filter=session_filter,
            risk_per_trade=1.0,
            enable_regime_filter=True,
        )
        result = analyze_market_v21(payload)
    except (MT5MultiTimeframeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    return StrategyV21AnalysisResponse(
        symbol=batch.symbol,
        timeframe=batch.timeframe,
        data_source="MT5_REAL_COMPLETED_CANDLES",
        mt5_server=batch.server,
        instrument_type=result.instrument_type,
        market_regime=result.market_regime,
        decision=result.decision,
        candidate_direction=result.candidate_direction,
        entry_setup=result.entry_setup,
        confidence=result.confidence,
        minimum_confidence=result.minimum_confidence,
        threshold_passed=result.threshold_passed,
        higher_timeframe_alignment=result.higher_timeframe_alignment,
        context_timeframes_used=result.context_timeframes_used,
        context_scores=result.context_scores,
        session_filter_passed=result.session_filter_passed,
        effective_session=result.effective_session,
        spread_filter_passed=result.spread_filter_passed,
        spread_atr_ratio=result.spread_atr_ratio,
        engine_version=result.engine_version,
        allowed_to_trade=False,
        mode="ANALYSIS_ONLY",
        latest_candle_at=result.latest_candle_at,
        indicators=result.indicators,
        strategy_scores=result.strategy_scores,
        reasons=result.reasons,
        rejection_codes=result.rejection_codes,
        warnings=result.warnings,
        learning_ready=True,
        learning_snapshot=result.learning_snapshot,
    )


@router.post(
    "/backtesting/v21-run",
    response_model=StrategyV21BacktestResponse,
    summary="Run cost-aware historical backtesting with the same V2.1 signal engine",
)
async def backtest_v21(
    payload: StrategyV21BacktestRequest,
    _current_user: CurrentUser,
) -> StrategyV21BacktestResponse:
    try:
        return await asyncio.to_thread(run_mt5_backtest_v21, payload)
    except MT5HistoryError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
