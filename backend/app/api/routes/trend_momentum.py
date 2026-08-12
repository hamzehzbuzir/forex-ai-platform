import asyncio

from fastapi import APIRouter, HTTPException, Query, status

from app.ai.trend_momentum_engine import ENGINE_VERSION, analyze_trend_momentum
from app.api.deps import CurrentUser
from app.backtesting.trend_momentum_engine import run_trend_momentum_backtest
from app.schemas.trend_momentum import (
    SessionFilterTM,
    TrendMomentumAnalysisResponse,
    TrendMomentumBacktestRequest,
    TrendMomentumBacktestResponse,
)
from app.services.mt5_history_service import MT5HistoryError
from app.services.mt5_multi_timeframe import (
    MT5MultiTimeframeError,
    read_multi_timeframe_candles,
)

router = APIRouter(tags=["Trend Momentum MTF V1 Research"])


@router.get(
    "/ai/mt5-trend-momentum-v1",
    response_model=TrendMomentumAnalysisResponse,
    summary="Analyze live completed MT5 candles with TREND_MOMENTUM_MTF_V1",
)
async def mt5_trend_momentum_v1(
    _current_user: CurrentUser,
    symbol: str = Query(default="EURUSD", min_length=3, max_length=30),
    timeframe: str = Query(default="M15", pattern="^(M5|M15|M30)$"),
    minimum_confidence: float = Query(default=70.0, ge=50.0, le=95.0),
    breakout_lookback: int = Query(default=20, ge=10, le=100),
    session_filter: SessionFilterTM = Query(default="LONDON_NEW_YORK"),
    maximum_spread_atr_ratio: float = Query(default=0.15, ge=0.01, le=1.0),
) -> TrendMomentumAnalysisResponse:
    try:
        batch = await asyncio.to_thread(
            read_multi_timeframe_candles,
            symbol=symbol,
            timeframe=timeframe,
            primary_count=300,
            context_count=260,
        )
        result = analyze_trend_momentum(
            symbol=batch.symbol,
            timeframe=batch.timeframe,
            candles=batch.candles,
            context_candles=batch.context_candles,
            point_size=batch.point,
            spread_points=batch.spread_points,
            minimum_confidence=minimum_confidence,
            breakout_lookback=breakout_lookback,
            maximum_spread_atr_ratio=maximum_spread_atr_ratio,
            session_filter=session_filter,
        )
    except (MT5MultiTimeframeError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc

    return TrendMomentumAnalysisResponse(
        symbol=batch.symbol,
        timeframe=batch.timeframe,
        data_source="MT5_REAL_COMPLETED_CANDLES",
        mt5_server=batch.server,
        instrument_type=result.instrument_type,
        market_regime=result.market_regime,
        decision=result.decision,
        candidate_direction=result.candidate_direction,
        confidence=result.confidence,
        minimum_confidence=result.minimum_confidence,
        threshold_passed=result.threshold_passed,
        breakout_lookback=result.breakout_lookback,
        breakout_level=result.breakout_level,
        breakout_distance_atr=result.breakout_distance_atr,
        h1_trend=result.h1_trend,
        h4_trend=result.h4_trend,
        primary_trend=result.primary_trend,
        session_filter_passed=result.session_filter_passed,
        effective_session=result.effective_session,
        spread_filter_passed=result.spread_filter_passed,
        spread_atr_ratio=result.spread_atr_ratio,
        engine_version=ENGINE_VERSION,
        allowed_to_trade=False,
        mode="ANALYSIS_ONLY",
        latest_candle_at=result.latest_candle_at,
        indicators=result.indicators,
        reasons=result.reasons,
        rejection_codes=result.rejection_codes,
        warnings=result.warnings,
        learning_ready=True,
        learning_snapshot=result.learning_snapshot,
    )


@router.post(
    "/backtesting/trend-momentum-v1-run",
    response_model=TrendMomentumBacktestResponse,
    summary="Run cost-aware TREND_MOMENTUM_MTF_V1 historical research",
)
async def trend_momentum_v1_backtest(
    payload: TrendMomentumBacktestRequest,
    _current_user: CurrentUser,
) -> TrendMomentumBacktestResponse:
    try:
        return await asyncio.to_thread(run_trend_momentum_backtest, payload)
    except MT5HistoryError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
