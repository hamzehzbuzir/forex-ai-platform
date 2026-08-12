import asyncio

from fastapi import APIRouter, HTTPException, status

from app.api.deps import CurrentUser
from app.backtesting.engine import run_mt5_backtest
from app.backtesting.v2_engine import (
    run_mt5_backtest_v2,
    run_mt5_optimization,
    run_mt5_walk_forward,
)
from app.schemas.backtesting import BacktestRequest, BacktestResponse
from app.schemas.backtesting_v2 import (
    BacktestV2Request,
    BacktestV2Response,
    OptimizationRequest,
    OptimizationResponse,
    WalkForwardRequest,
    WalkForwardResponse,
)
from app.services.mt5_history_service import MT5HistoryError


router = APIRouter(
    prefix="/backtesting",
    tags=["Backtesting"],
)


def _raise_backtesting_http_error(exc: Exception) -> None:
    raise HTTPException(
        status_code=(
            status.HTTP_503_SERVICE_UNAVAILABLE
            if isinstance(exc, MT5HistoryError)
            else status.HTTP_400_BAD_REQUEST
        ),
        detail=str(exc),
    ) from exc


@router.post(
    "/mt5-run",
    response_model=BacktestResponse,
    summary="Run the original V1 historical backtest",
)
async def run_mt5_backtest_endpoint(
    payload: BacktestRequest,
    _current_user: CurrentUser,
) -> BacktestResponse:
    try:
        return await asyncio.to_thread(run_mt5_backtest, payload)
    except (MT5HistoryError, ValueError) as exc:
        _raise_backtesting_http_error(exc)


@router.post(
    "/v2-run",
    response_model=BacktestV2Response,
    summary="Run a cost-aware V2 historical backtest",
)
async def run_mt5_backtest_v2_endpoint(
    payload: BacktestV2Request,
    _current_user: CurrentUser,
) -> BacktestV2Response:
    try:
        return await asyncio.to_thread(run_mt5_backtest_v2, payload)
    except (MT5HistoryError, ValueError) as exc:
        _raise_backtesting_http_error(exc)


@router.post(
    "/v2-optimize",
    response_model=OptimizationResponse,
    summary="Optimize V2 parameters on one historical sample",
)
async def run_mt5_optimization_endpoint(
    payload: OptimizationRequest,
    _current_user: CurrentUser,
) -> OptimizationResponse:
    try:
        return await asyncio.to_thread(run_mt5_optimization, payload)
    except (MT5HistoryError, ValueError) as exc:
        _raise_backtesting_http_error(exc)


@router.post(
    "/walk-forward",
    response_model=WalkForwardResponse,
    summary="Run expanding-window walk-forward validation",
)
async def run_mt5_walk_forward_endpoint(
    payload: WalkForwardRequest,
    _current_user: CurrentUser,
) -> WalkForwardResponse:
    try:
        return await asyncio.to_thread(run_mt5_walk_forward, payload)
    except (MT5HistoryError, ValueError) as exc:
        _raise_backtesting_http_error(exc)
