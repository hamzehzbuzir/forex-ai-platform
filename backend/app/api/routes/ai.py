import asyncio

from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status

from sqlalchemy import select

from app.ai.decision_engine import analyze_market
from app.ai.demo_data import build_demo_candles
from app.api.deps import CurrentUser, DatabaseSession
from app.core.enums import ConnectionStatus
from app.core.security import decrypt_text
from app.models.mt5_account import MT5Account
from app.schemas.ai_analysis import AIAnalysisRequest, AIAnalysisResponse, SessionFilter
from app.services.mt5_multi_timeframe import (
    MT5MultiTimeframeError,
    list_tradeable_symbols,
    read_multi_timeframe_candles,
)

router = APIRouter(prefix="/ai", tags=["AI Trading"])


async def _owned_mt5_account_for_ai(
    db: DatabaseSession,
    *,
    user_id: UUID,
    account_id: UUID,
) -> MT5Account:
    result = await db.execute(
        select(MT5Account).where(
            MT5Account.id == account_id,
            MT5Account.user_id == user_id,
        )
    )

    account = result.scalar_one_or_none()

    if account is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="MT5 account not found.",
        )

    return account


def _stored_mt5_login(
    account: MT5Account,
) -> int:
    account_number = decrypt_text(
        account.encrypted_account_number
    ).strip()

    if not account_number.isdigit():
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=(
                "Stored MT5 account identity "
                "is invalid."
            ),
        )

    return int(account_number)


@router.post("/analyze", response_model=AIAnalysisResponse)
async def analyze_ai_signal(
    payload: AIAnalysisRequest,
    _current_user: CurrentUser,
) -> AIAnalysisResponse:
    return analyze_market(payload)


@router.get("/demo-analysis", response_model=AIAnalysisResponse)
async def demo_ai_analysis(
    _current_user: CurrentUser,
    symbol: str = Query(default="XAUUSD", min_length=3, max_length=30),
    timeframe: str = Query(default="M15"),
    minimum_confidence: float = Query(default=70.0, ge=50.0, le=95.0),
) -> AIAnalysisResponse:
    candles = build_demo_candles()
    analysis = analyze_market(
        AIAnalysisRequest(
            symbol=symbol,
            timeframe=timeframe,
            candles=candles,
            minimum_confidence=minimum_confidence,
            risk_per_trade=1.0,
        )
    )
    return analysis.model_copy(
        update={
            "data_source": "DEMO_CANDLES",
            "candle_count": len(candles),
            "latest_candle_at": candles[-1].timestamp,
        }
    )


async def _mt5_analysis(
    *,
    symbol: str,
    timeframe: str,
    minimum_confidence: float,
    candle_count: int,
    context_count: int,
    session_filter: SessionFilter,
    maximum_spread_points: float | None,
    expected_login: int | None = None,
    expected_server: str | None = None,
    mt5_account_id: UUID | None = None,
) -> AIAnalysisResponse:
    try:
        batch = await asyncio.to_thread(
            read_multi_timeframe_candles,
            symbol=symbol,
            timeframe=timeframe,
            primary_count=candle_count,
            context_count=context_count,
            expected_login=expected_login,
            expected_server=expected_server,
        )
    except MT5MultiTimeframeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    analysis = analyze_market(
        AIAnalysisRequest(
            symbol=batch.symbol,
            timeframe=batch.timeframe,
            candles=batch.candles,
            context_candles=batch.context_candles,
            minimum_confidence=minimum_confidence,
            risk_per_trade=1.0,
            point_size=batch.point if batch.point > 0.0 else None,
            spread_points=batch.spread_points,
            maximum_spread_points=maximum_spread_points,
            session_filter=session_filter,
        )
    )

    return analysis.model_copy(
        update={
            "data_source": "MT5_DEMO_REAL_MULTI_TIMEFRAME_DATA",
            "candle_count": len(batch.candles),
            "latest_candle_at": batch.latest_candle_at,
            "mt5_server": batch.server,
            "mt5_account_id": mt5_account_id,
            "allowed_to_trade": False,
            "mode": "ANALYSIS_ONLY",
            "warnings": [
                *analysis.warnings,
                "Read-only MT5 mode is active. No order was sent to the terminal.",
            ],
        }
    )


@router.get(
    "/mt5-accounts/{account_id}/analysis",
    response_model=AIAnalysisResponse,
)
async def mt5_account_ai_analysis(
    account_id: UUID,
    current_user: CurrentUser,
    db: DatabaseSession,
    symbol: str = Query(
        default="XAUUSD",
        min_length=3,
        max_length=30,
    ),
    timeframe: str = Query(default="M15"),
    minimum_confidence: float = Query(
        default=70.0,
        ge=50.0,
        le=95.0,
    ),
    candle_count: int = Query(
        default=200,
        ge=60,
        le=500,
    ),
    context_count: int = Query(
        default=120,
        ge=30,
        le=500,
    ),
    session_filter: SessionFilter = Query(
        default="AUTO",
    ),
    maximum_spread_points: float | None = Query(
        default=None,
        ge=0.0,
    ),
) -> AIAnalysisResponse:
    account = await _owned_mt5_account_for_ai(
        db,
        user_id=current_user.id,
        account_id=account_id,
    )

    if (
        account.connection_status
        != ConnectionStatus.CONNECTED
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "The selected MT5 account is "
                "marked as disconnected."
            ),
        )

    expected_login = _stored_mt5_login(
        account
    )

    return await _mt5_analysis(
        symbol=symbol,
        timeframe=timeframe,
        minimum_confidence=minimum_confidence,
        candle_count=candle_count,
        context_count=context_count,
        session_filter=session_filter,
        maximum_spread_points=(
            maximum_spread_points
        ),
        expected_login=expected_login,
        expected_server=account.server_name,
        mt5_account_id=account.id,
    )


@router.get("/mt5-analysis", response_model=AIAnalysisResponse)
@router.get("/mt5-analysis-v2", response_model=AIAnalysisResponse)
async def mt5_ai_analysis_v2(
    _current_user: CurrentUser,
    symbol: str = Query(default="XAUUSD", min_length=3, max_length=30),
    timeframe: str = Query(default="M15"),
    minimum_confidence: float = Query(default=70.0, ge=50.0, le=95.0),
    candle_count: int = Query(default=200, ge=60, le=500),
    context_count: int = Query(default=120, ge=30, le=500),
    session_filter: SessionFilter = Query(default="AUTO"),
    maximum_spread_points: float | None = Query(default=None, ge=0.0),
) -> AIAnalysisResponse:
    return await _mt5_analysis(
        symbol=symbol,
        timeframe=timeframe,
        minimum_confidence=minimum_confidence,
        candle_count=candle_count,
        context_count=context_count,
        session_filter=session_filter,
        maximum_spread_points=maximum_spread_points,
    )


@router.get("/mt5-symbols")
async def mt5_symbols(
    _current_user: CurrentUser,
    search: str = Query(default="", max_length=30),
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, object]:
    try:
        symbols = await asyncio.to_thread(
            list_tradeable_symbols,
            search=search,
            limit=limit,
        )
    except MT5MultiTimeframeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return {
        "count": len(symbols),
        "symbols": symbols,
        "execution_enabled": False,
    }


@router.get(
    "/mt5-accounts/{account_id}/engine-v11-analysis"
)
async def mt5_account_ai_engine_v11_analysis(
    account_id: UUID,
    current_user: CurrentUser,
    db: DatabaseSession,
    strategy: str = Query(
        default="ema_trend_following",
        min_length=3,
        max_length=100,
    ),
    symbol: str = Query(
        default="XAUUSD",
        min_length=3,
        max_length=30,
    ),
    timeframe: str = Query(
        default="M15",
    ),
    candle_count: int = Query(
        default=300,
        ge=250,
        le=500,
    ),
):
    """
    Read-only AI Engine V1.1 analysis.

    Security:
    - account ownership is verified
    - selected account login is verified
    - selected account server is verified
    - no MT5 password is accepted here
    - no order is sent
    - result is always ANALYSIS_ONLY
    """

    from app.services.ai_engine_adapter import (
        AIEngineAdapter,
    )

    account = await _owned_mt5_account_for_ai(
        db,
        user_id=current_user.id,
        account_id=account_id,
    )

    if (
        account.connection_status
        != ConnectionStatus.CONNECTED
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "The selected MT5 account is "
                "marked as disconnected."
            ),
        )

    expected_login = _stored_mt5_login(
        account
    )

    try:
        batch = await asyncio.to_thread(
            read_multi_timeframe_candles,
            symbol=symbol,
            timeframe=timeframe,
            primary_count=candle_count,
            context_count=120,
            expected_login=expected_login,
            expected_server=account.server_name,
        )

        adapter = AIEngineAdapter()

        analysis = (
            adapter.analyze_selected_strategy(
                candles=batch.candles,
                symbol=batch.symbol,
                strategy_name=strategy,
            )
        )

    except MT5MultiTimeframeError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    result = analysis.to_dict()

    result.update(
        {
            "mt5_account_id": str(account.id),
            "mt5_server": batch.server,
            "timeframe": batch.timeframe,
            "latest_candle_at": (
                batch.latest_candle_at.isoformat()
            ),
            "candle_count": len(batch.candles),
            "currency": batch.currency,
            "spread_points": (
                batch.spread_points
            ),
            "minimum_confidence": 0.70,
            "allowed_to_trade": False,
            "mode": "ANALYSIS_ONLY",
        }
    )

    return result


@router.get(
    "/mt5-accounts/{account_id}/engine-v11-demo-preflight"
)
async def mt5_account_ai_engine_v11_demo_preflight(
    account_id: UUID,
    current_user: CurrentUser,
    db: DatabaseSession,

    strategy: str = Query(
        default="macd_momentum",
        min_length=3,
        max_length=100,
    ),

    symbol: str = Query(
        default="GBPUSD",
        min_length=3,
        max_length=30,
    ),

    timeframe: str = Query(
        default="H4",
    ),

    candle_count: int = Query(
        default=300,
        ge=250,
        le=500,
    ),
):
    """
    Read-only DEMO execution pre-flight.

    NEVER sends an MT5 order.
    """

    from app.services.ai_engine_adapter import (
        evaluate_demo_cold_start_preflight,
    )

    account = await _owned_mt5_account_for_ai(
        db,
        user_id=current_user.id,
        account_id=account_id,
    )

    mode_value = getattr(
        account.trading_mode,
        "value",
        account.trading_mode,
    )

    if str(mode_value).upper() != "DEMO":

        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "AI execution preflight is restricted "
                "to DEMO MT5 accounts."
            ),
        )

    if (
        account.connection_status
        != ConnectionStatus.CONNECTED
    ):

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "The selected MT5 account "
                "is disconnected."
            ),
        )

    expected_login = _stored_mt5_login(
        account
    )

    try:

        batch = await asyncio.to_thread(
            read_multi_timeframe_candles,

            symbol=symbol,
            timeframe=timeframe,

            primary_count=candle_count,
            context_count=120,

            expected_login=expected_login,
            expected_server=account.server_name,
            require_live_quote=True,
        )

        if not batch.trade_allowed:

            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "The selected MT5 account "
                    "does not currently allow trading."
                ),
            )

        if not batch.trade_expert:

            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "MT5 algorithmic/expert trading "
                    "is not currently allowed."
                ),
            )

        result = (
            evaluate_demo_cold_start_preflight(
                candles=batch.candles,

                symbol=batch.symbol,
                strategy_name=strategy,

                equity=batch.equity,

                open_positions=(
                    batch.open_positions
                ),

                spread_price=(
                    batch.spread_price
                ),

                tick_size=(
                    batch.tick_size
                ),

                tick_value_per_lot=(
                    batch.tick_value_per_lot
                ),

                contract_size=(
                    batch.contract_size
                ),

                volume_min=(
                    batch.volume_min
                ),

                volume_max=(
                    batch.volume_max
                ),

                volume_step=(
                    batch.volume_step
                ),

                user_id=str(
                    current_user.id
                ),

                account_id=str(
                    account.id
                ),

                timeframe=(
                    batch.timeframe
                ),

                broker_server=(
                    batch.server
                ),
            )
        )

    except MT5MultiTimeframeError as exc:

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    except ValueError as exc:

        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    result.update(
        {
            "mt5_account_id": str(
                account.id
            ),

            "mt5_server": (
                batch.server
            ),

            "symbol": (
                batch.symbol
            ),

            "timeframe": (
                batch.timeframe
            ),

            "balance": (
                batch.balance
            ),

            "equity": (
                batch.equity
            ),

            "bid": (
                batch.bid
            ),

            "ask": (
                batch.ask
            ),

            "spread_price": (
                batch.spread_price
            ),

            "spread_points": (
                batch.spread_points
            ),

            "open_positions_count": len(
                batch.open_positions
            ),

            "broker_symbol_spec": {
                "tick_size": (
                    batch.tick_size
                ),

                "tick_value_per_lot": (
                    batch.tick_value_per_lot
                ),

                "contract_size": (
                    batch.contract_size
                ),

                "volume_min": (
                    batch.volume_min
                ),

                "volume_max": (
                    batch.volume_max
                ),

                "volume_step": (
                    batch.volume_step
                ),
            },

            "execution_enabled": False,
            "order_check_performed": False,
            "order_sent": False,

            "mode": (
                "DEMO_PREFLIGHT_ONLY"
            ),
        }
    )

    return result
