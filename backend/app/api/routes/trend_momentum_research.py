import asyncio

from fastapi import APIRouter, HTTPException, status

from app.api.deps import CurrentUser
from app.research.trend_momentum_harness import run_trend_momentum_research
from app.schemas.trend_momentum_research import (
    TrendMomentumResearchRequest,
    TrendMomentumResearchResponse,
)
from app.services.mt5_history_service import MT5HistoryError

router = APIRouter(tags=["Trend Momentum Research Harness V1.1"])


@router.post(
    "/research/trend-momentum-v11-run",
    response_model=TrendMomentumResearchResponse,
    summary="Run a frozen-snapshot Trend Momentum research grid",
)
async def trend_momentum_research_v11(
    payload: TrendMomentumResearchRequest,
    _current_user: CurrentUser,
) -> TrendMomentumResearchResponse:
    try:
        return await asyncio.to_thread(run_trend_momentum_research, payload)
    except MT5HistoryError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
