from decimal import Decimal
from uuid import UUID

from fastapi import (
    APIRouter,
    HTTPException,
    status,
)
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError

from app.api.deps import (
    CurrentUser,
    DatabaseSession,
)
from app.core.enums import ConnectionStatus, TradingMode
from app.core.security import (
    EncryptionError,
    decrypt_text,
    encrypt_text,
    fingerprint_mt5_account,
    mask_account_number,
)
from app.models.ai_learning_sample import AILearningSample
from app.models.ai_trade_decision import AITradeDecision
from app.models.mt5_account import MT5Account
from app.models.mt5_deal import MT5Deal
from app.models.mt5_position_snapshot import MT5PositionSnapshot
from app.schemas.common import MessageResponse
from app.schemas.mt5_account import (
    MT5AccountCreate,
    MT5AccountDetailResponse,
    MT5AccountListResponse,
    MT5AccountResponse,
    MT5AccountUpdate,
    MT5BalancePointResponse,
    MT5ClosedTradeListResponse,
    MT5ClosedTradeResponse,
    MT5ConnectRequest,
    MT5DailyPerformanceResponse,
    MT5DealListResponse,
    MT5DealResponse,
    MT5PositionListResponse,
    MT5PositionResponse,
    MT5TradeAnalyticsResponse,
)
from app.services.mt5_service import (
    MT5AccountSnapshot,
    MT5ConnectionError,
    MT5DealData,
    MT5PositionData,
    verify_mt5_connection,
)
from app.services.mt5_trade_analytics import (
    calculate_trade_analytics,
)
from app.services.mt5_trade_reconstruction import (
    reconstruct_closed_trades,
)
from app.services.notification_service import (
    create_notification,
)

router = APIRouter(
    prefix="/mt5-accounts",
    tags=["MT5 Accounts"],
)

#: Ticket batches are split before being sent as IN (...) parameters. A first
#: history sync can carry far more tickets than SQLite's default variable
#: limit (32766) allows in a single statement.
_TICKET_QUERY_CHUNK = 500


def account_response(
    account: MT5Account,
) -> MT5AccountResponse:
    try:
        masked_account_number = mask_account_number(
            decrypt_text(account.encrypted_account_number)
        )
    except EncryptionError:
        # A rotated local encryption key must not make the entire Settings
        # page fail. The user can reconnect with the account number to
        # re-encrypt it using the active key.
        masked_account_number = "Not available"

    return MT5AccountResponse(
        id=account.id,
        account_name=account.account_name,
        broker_name=account.broker_name,
        server_name=account.server_name,
        masked_account_number=masked_account_number,
        trading_mode=account.trading_mode,
        connection_status=(
            account.connection_status
        ),
        maximum_open_trades=(
            account.maximum_open_trades
        ),
        risk_per_trade_percent=float(
            account.risk_per_trade_percent
        ),
        maximum_daily_loss_percent=float(
            account.maximum_daily_loss_percent
        ),
        ai_trading_enabled=account.ai_trading_enabled,
        created_at=account.created_at,
        updated_at=account.updated_at,
        last_connected_at=(
            account.last_connected_at
        ),
        broker_company=account.broker_company,
        currency=account.currency,
        leverage=account.leverage,
        balance=(
            float(account.balance)
            if account.balance is not None
            else None
        ),
        equity=(
            float(account.equity)
            if account.equity is not None
            else None
        ),
        profit=(
            float(account.profit)
            if account.profit is not None
            else None
        ),
        margin=(
            float(account.margin)
            if account.margin is not None
            else None
        ),
        margin_free=(
            float(account.margin_free)
            if account.margin_free is not None
            else None
        ),
        margin_level=(
            float(account.margin_level)
            if account.margin_level is not None
            else None
        ),
        trade_allowed=account.trade_allowed,
        trade_expert=account.trade_expert,
        positions_count=account.positions_count,
        orders_count=account.orders_count,
        last_synced_at=account.last_synced_at,
        terminal_path=account.terminal_path,
    )


def apply_mt5_snapshot(
    account: MT5Account,
    snapshot: MT5AccountSnapshot,
) -> None:
    account.connection_status = (
        ConnectionStatus.CONNECTED
    )

    account.last_connected_at = snapshot.connected_at

    if snapshot.synced_at is not None:
        account.last_synced_at = snapshot.synced_at

    fields = (
        "broker_company",
        "currency",
        "leverage",
        "balance",
        "equity",
        "profit",
        "margin",
        "margin_free",
        "margin_level",
        "trade_allowed",
        "trade_expert",
        "positions_count",
        "orders_count",
    )

    for field_name in fields:
        value = getattr(snapshot, field_name)

        if value is not None:
            setattr(account, field_name, value)


def _decimal(value: float) -> Decimal:
    return Decimal(str(value))


def position_response(
    position: MT5PositionSnapshot,
) -> MT5PositionResponse:

    return MT5PositionResponse(
        ticket=position.ticket,
        identifier=position.identifier,
        magic=position.magic,
        reason=position.reason,
        symbol=position.symbol,
        side=position.side,
        volume=float(position.volume),
        entry_price=float(position.entry_price),
        current_price=float(position.current_price),
        stop_loss=(
            float(position.stop_loss)
            if position.stop_loss is not None
            else None
        ),
        take_profit=(
            float(position.take_profit)
            if position.take_profit is not None
            else None
        ),
        profit=float(position.profit),
        swap=float(position.swap),
        comment=position.comment,
        external_id=position.external_id,
        opened_at=position.opened_at,
        broker_updated_at=position.broker_updated_at,
        captured_at=position.captured_at,
    )


def apply_position_data(
    row: MT5PositionSnapshot,
    position: MT5PositionData,
) -> None:

    row.identifier = position.identifier
    row.magic = position.magic
    row.reason = position.reason

    row.symbol = position.symbol
    row.side = position.side

    row.volume = _decimal(position.volume)

    row.entry_price = _decimal(
        position.entry_price
    )

    row.current_price = _decimal(
        position.current_price
    )

    row.stop_loss = (
        _decimal(position.stop_loss)
        if position.stop_loss is not None
        else None
    )

    row.take_profit = (
        _decimal(position.take_profit)
        if position.take_profit is not None
        else None
    )

    row.profit = _decimal(position.profit)
    row.swap = _decimal(position.swap)

    row.comment = position.comment
    row.external_id = position.external_id

    row.opened_at = position.opened_at
    row.broker_updated_at = (
        position.broker_updated_at
    )

    row.captured_at = position.captured_at


async def sync_mt5_position_snapshots(
    db: DatabaseSession,
    *,
    account: MT5Account,
    user_id: UUID,
    positions: tuple[MT5PositionData, ...],
) -> None:

    result = await db.execute(
        select(MT5PositionSnapshot).where(
            MT5PositionSnapshot.user_id
            == user_id,
            MT5PositionSnapshot.account_id
            == account.id,
        )
    )

    existing_rows = list(
        result.scalars().all()
    )

    existing_by_ticket = {
        row.ticket: row
        for row in existing_rows
    }

    incoming_tickets: set[int] = set()

    for position in positions:

        incoming_tickets.add(position.ticket)

        row = existing_by_ticket.get(
            position.ticket
        )

        if row is None:

            row = MT5PositionSnapshot(
                user_id=user_id,
                account_id=account.id,
                ticket=position.ticket,
                symbol=position.symbol,
                side=position.side,
                volume=_decimal(
                    position.volume
                ),
                entry_price=_decimal(
                    position.entry_price
                ),
                current_price=_decimal(
                    position.current_price
                ),
                profit=_decimal(
                    position.profit
                ),
                swap=_decimal(
                    position.swap
                ),
                opened_at=position.opened_at,
                captured_at=(
                    position.captured_at
                ),
            )

            db.add(row)

        apply_position_data(
            row,
            position,
        )

    stale_tickets = [
        row.ticket
        for row in existing_rows
        if row.ticket not in incoming_tickets
    ]

    if stale_tickets:
        # One statement instead of an await per closed position. Expiring the
        # loaded rows keeps the identity map from serving deleted objects
        # later in this session.
        for chunk_start in range(
            0,
            len(stale_tickets),
            _TICKET_QUERY_CHUNK,
        ):
            ticket_chunk = stale_tickets[
                chunk_start : chunk_start
                + _TICKET_QUERY_CHUNK
            ]

            await db.execute(
                delete(MT5PositionSnapshot).where(
                    MT5PositionSnapshot.user_id
                    == user_id,
                    MT5PositionSnapshot.account_id
                    == account.id,
                    MT5PositionSnapshot.ticket.in_(
                        ticket_chunk
                    ),
                )
            )

        stale_ticket_set = set(stale_tickets)

        for row in existing_rows:
            if row.ticket in stale_ticket_set:
                db.expunge(row)

    account.positions_count = len(positions)


def deal_response(
    deal: MT5Deal,
) -> MT5DealResponse:

    return MT5DealResponse(
        deal_ticket=deal.deal_ticket,
        order_ticket=deal.order_ticket,
        position_id=deal.position_id,
        time_msc=deal.time_msc,

        deal_type=deal.deal_type,
        entry_type=deal.entry_type,

        magic=deal.magic,
        reason=deal.reason,

        symbol=deal.symbol,

        volume=float(deal.volume),
        price=float(deal.price),

        commission=float(deal.commission),
        swap=float(deal.swap),
        profit=float(deal.profit),
        fee=float(deal.fee),

        comment=deal.comment,
        external_id=deal.external_id,

        executed_at=deal.executed_at,
        captured_at=deal.captured_at,
    )


def apply_deal_data(
    row: MT5Deal,
    deal: MT5DealData,
) -> None:

    row.order_ticket = deal.order_ticket
    row.position_id = deal.position_id
    row.time_msc = deal.time_msc

    row.deal_type = deal.deal_type
    row.entry_type = deal.entry_type

    row.magic = deal.magic
    row.reason = deal.reason

    row.symbol = deal.symbol

    row.volume = _decimal(deal.volume)
    row.price = _decimal(deal.price)

    row.commission = _decimal(
        deal.commission
    )

    row.swap = _decimal(deal.swap)
    row.profit = _decimal(deal.profit)
    row.fee = _decimal(deal.fee)

    row.comment = deal.comment
    row.external_id = deal.external_id

    row.executed_at = deal.executed_at
    row.captured_at = deal.captured_at


async def sync_mt5_deals(
    db: DatabaseSession,
    *,
    account: MT5Account,
    user_id: UUID,
    deals: tuple[MT5DealData, ...],
) -> None:

    if not deals:
        return

    # Only the tickets in this batch can possibly be updated, so match on
    # them directly. Loading every historical deal for the account just to
    # build this lookup made each sync scan and hydrate the account's whole
    # trade history, which grows without bound.
    existing_by_ticket: dict[int, MT5Deal] = {}

    incoming_deal_tickets = [
        deal.deal_ticket for deal in deals
    ]

    for chunk_start in range(
        0,
        len(incoming_deal_tickets),
        _TICKET_QUERY_CHUNK,
    ):
        ticket_chunk = incoming_deal_tickets[
            chunk_start : chunk_start
            + _TICKET_QUERY_CHUNK
        ]

        result = await db.execute(
            select(MT5Deal).where(
                MT5Deal.user_id == user_id,
                MT5Deal.account_id == account.id,
                MT5Deal.deal_ticket.in_(
                    ticket_chunk
                ),
            )
        )

        for row in result.scalars().all():
            existing_by_ticket[
                row.deal_ticket
            ] = row

    for deal in deals:

        row = existing_by_ticket.get(
            deal.deal_ticket
        )

        if row is None:

            row = MT5Deal(
                user_id=user_id,
                account_id=account.id,

                deal_ticket=deal.deal_ticket,

                deal_type=deal.deal_type,
                entry_type=deal.entry_type,

                volume=_decimal(
                    deal.volume
                ),

                price=_decimal(
                    deal.price
                ),

                commission=_decimal(
                    deal.commission
                ),

                swap=_decimal(
                    deal.swap
                ),

                profit=_decimal(
                    deal.profit
                ),

                fee=_decimal(
                    deal.fee
                ),

                executed_at=deal.executed_at,
                captured_at=deal.captured_at,
            )

            db.add(row)

        apply_deal_data(
            row,
            deal,
        )


def closed_trade_response(
    trade,
    *,
    learning_enrichment: dict | None = None,
) -> MT5ClosedTradeResponse:

    enrichment = learning_enrichment or {}

    return MT5ClosedTradeResponse(
        position_id=trade.position_id,
        symbol=trade.symbol,
        side=trade.side,

        volume=trade.volume,

        average_entry_price=(
            trade.average_entry_price
        ),

        average_exit_price=(
            trade.average_exit_price
        ),

        opened_at=trade.opened_at,
        closed_at=trade.closed_at,

        gross_profit=trade.gross_profit,
        commission=trade.commission,
        swap=trade.swap,
        fee=trade.fee,
        net_profit=trade.net_profit,

        deal_tickets=list(
            trade.deal_tickets
        ),

        close_deal_tickets=list(
            trade.close_deal_tickets
        ),

        strategy=enrichment.get("strategy"),
        stop_loss=enrichment.get("stop_loss"),
        take_profit=enrichment.get("take_profit"),
        risk_percent=enrichment.get("risk_percent"),
        entry_reason=enrichment.get("entry_reason"),

        why_win=enrichment.get("why_win"),
        why_loss=enrichment.get("why_loss"),
        exit_reason=enrichment.get("exit_reason"),
        ai_lesson=enrichment.get("ai_lesson"),

        management_actions=enrichment.get("management_actions"),
    )


async def owned_account(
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

    if not account:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="MT5 account not found.",
        )

    return account


@router.get(
    "",
    response_model=MT5AccountListResponse,
)
async def list_mt5_accounts(
    current_user: CurrentUser,
    db: DatabaseSession,
) -> MT5AccountListResponse:
    result = await db.execute(
        select(MT5Account)
        .where(
            MT5Account.user_id
            == current_user.id
        )
        .order_by(
            MT5Account.created_at.desc()
        )
    )
    accounts = list(result.scalars().all())

    return MT5AccountListResponse(
        accounts=[
            account_response(account)
            for account in accounts
        ],
        used=len(accounts),
        limit=current_user.account_limit,
    )


@router.post(
    "",
    response_model=MT5AccountDetailResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_mt5_account(
    payload: MT5AccountCreate,
    current_user: CurrentUser,
    db: DatabaseSession,
) -> MT5AccountDetailResponse:
    count_result = await db.execute(
        select(func.count(MT5Account.id)).where(
            MT5Account.user_id
            == current_user.id
        )
    )
    used_accounts = int(
        count_result.scalar_one()
    )

    if used_accounts >= current_user.account_limit:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"{current_user.plan.value} allows "
                f"up to {current_user.account_limit} "
                "MT5 account(s)."
            ),
        )

    try:
        snapshot = (
            await verify_mt5_connection(
                broker_name=payload.broker_name,
                server_name=payload.server_name,
                account_number=payload.account_number,
                trading_password=(
                    payload.trading_password
                ),
            )
        )
    except MT5ConnectionError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    # The broker itself is the only trustworthy source for real-vs-demo.
    # snapshot.is_demo is None when MT5_CONNECTOR_MODE=mock (local/dev
    # testing without a real broker connection) - in that case we fall
    # back to whatever the user picked, exactly like before. Once a real
    # connection succeeds, the broker's answer is authoritative: if it
    # disagrees with what the trader selected in the form, we reject
    # instead of silently trusting the UI toggle.
    verified_trading_mode = payload.trading_mode

    if snapshot.is_demo is not None:
        verified_trading_mode = (
            TradingMode.DEMO
            if snapshot.is_demo
            else TradingMode.LIVE
        )

        if verified_trading_mode != payload.trading_mode:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    "Account type mismatch: the broker reports this "
                    f"login is a {snapshot.broker_trade_mode_label} "
                    f"account, but you selected "
                    f"{payload.trading_mode.value}. Please choose the "
                    "correct account type."
                ),
            )

    account = MT5Account(
        user_id=current_user.id,
        account_name=payload.account_name.strip(),
        broker_name=payload.broker_name.strip(),
        server_name=payload.server_name.strip(),
        encrypted_account_number=encrypt_text(
            payload.account_number.strip()
        ),
        account_fingerprint=(
            fingerprint_mt5_account(
                server_name=payload.server_name,
                account_number=(
                    payload.account_number
                ),
            )
        ),
        trading_mode=verified_trading_mode,
        maximum_open_trades=(
            payload.maximum_open_trades
        ),
        risk_per_trade_percent=_decimal(
            payload.risk_per_trade_percent
        ),
        maximum_daily_loss_percent=_decimal(
            payload.maximum_daily_loss_percent
        ),
        ai_trading_enabled=payload.ai_trading_enabled,
        connection_status=(
            ConnectionStatus.CONNECTED
        ),
        last_connected_at=snapshot.connected_at,
    )

    apply_mt5_snapshot(
        account,
        snapshot,
    )

    db.add(account)

    try:
        await db.flush()

        await sync_mt5_position_snapshots(
            db,
            account=account,
            user_id=current_user.id,
            positions=snapshot.positions,
        )

        await sync_mt5_deals(
            db,
            account=account,
            user_id=current_user.id,
            deals=snapshot.deals,
        )

        await db.commit()
        await db.refresh(account)
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "This MT5 account is already saved "
                "for the current user."
            ),
        ) from exc

    account_number = decrypt_text(
        account.encrypted_account_number
    )

    return MT5AccountDetailResponse(
        **account_response(account).model_dump(),
        account_number=account_number,
    )


@router.get(
    "/{account_id}",
    response_model=MT5AccountDetailResponse,
)
async def get_mt5_account(
    account_id: UUID,
    current_user: CurrentUser,
    db: DatabaseSession,
) -> MT5AccountDetailResponse:
    account = await owned_account(
        db,
        user_id=current_user.id,
        account_id=account_id,
    )

    try:
        account_number = decrypt_text(
            account.encrypted_account_number
        )
    except EncryptionError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "This saved account was encrypted with an older local key. "
                "Reconnect it with the account number to repair the record."
            ),
        ) from exc

    return MT5AccountDetailResponse(
        **account_response(account).model_dump(),
        account_number=account_number,
    )


@router.get(
    "/{account_id}/positions",
    response_model=MT5PositionListResponse,
)
async def list_mt5_positions(
    account_id: UUID,
    current_user: CurrentUser,
    db: DatabaseSession,
) -> MT5PositionListResponse:

    account = await owned_account(
        db,
        user_id=current_user.id,
        account_id=account_id,
    )

    result = await db.execute(
        select(MT5PositionSnapshot)
        .where(
            MT5PositionSnapshot.user_id
            == current_user.id,
            MT5PositionSnapshot.account_id
            == account.id,
        )
        .order_by(
            MT5PositionSnapshot.opened_at.desc()
        )
    )

    positions = list(
        result.scalars().all()
    )

    return MT5PositionListResponse(
        account_id=account.id,
        connection_status=(
            account.connection_status
        ),
        last_synced_at=(
            account.last_synced_at
        ),
        positions=[
            position_response(position)
            for position in positions
        ],
        count=len(positions),
    )


@router.get(
    "/{account_id}/history/deals",
    response_model=MT5DealListResponse,
)
async def list_mt5_deals(
    account_id: UUID,
    current_user: CurrentUser,
    db: DatabaseSession,
) -> MT5DealListResponse:

    account = await owned_account(
        db,
        user_id=current_user.id,
        account_id=account_id,
    )

    result = await db.execute(
        select(MT5Deal)
        .where(
            MT5Deal.user_id
            == current_user.id,

            MT5Deal.account_id
            == account.id,
        )
        .order_by(
            MT5Deal.executed_at.desc(),
            MT5Deal.deal_ticket.desc(),
        )
    )

    deals = list(
        result.scalars().all()
    )

    return MT5DealListResponse(
        account_id=account.id,

        connection_status=(
            account.connection_status
        ),

        last_synced_at=(
            account.last_synced_at
        ),

        deals=[
            deal_response(deal)
            for deal in deals
        ],

        count=len(deals),
    )


@router.get(
    "/{account_id}/history/trades",
    response_model=MT5ClosedTradeListResponse,
)
async def list_mt5_closed_trades(
    account_id: UUID,
    current_user: CurrentUser,
    db: DatabaseSession,
) -> MT5ClosedTradeListResponse:

    account = await owned_account(
        db,
        user_id=current_user.id,
        account_id=account_id,
    )

    result = await db.execute(
        select(MT5Deal)
        .where(
            MT5Deal.user_id
            == current_user.id,

            MT5Deal.account_id
            == account.id,
        )
        .order_by(
            MT5Deal.executed_at.asc(),
            MT5Deal.deal_ticket.asc(),
        )
    )

    deals = list(
        result.scalars().all()
    )

    trades = reconstruct_closed_trades(
        deals
    )

    # AI learning-sample enrichment: join AILearningSample +
    # AITradeDecision on mt5_position_ticket so closed trades can show
    # why the AI entered, why it won/lost, and the management-action
    # history - purely additive, read-only lookup keyed by ticket.
    learning_result = await db.execute(
        select(AILearningSample, AITradeDecision)
        .join(
            AITradeDecision,
            AITradeDecision.id == AILearningSample.decision_id,
        )
        .where(
            AILearningSample.account_id == account.id,
            AILearningSample.mt5_position_ticket.isnot(None),
        )
    )

    enrichment_by_ticket: dict[int, dict] = {}
    for sample, decision in learning_result.all():
        ticket = int(sample.mt5_position_ticket)

        diagnosis = (
            sample.post_trade_analysis.get("diagnosis")
            if isinstance(sample.post_trade_analysis, dict)
            else None
        )

        enrichment_by_ticket[ticket] = {
            "strategy": decision.strategy,
            "stop_loss": (
                float(decision.stop_loss)
                if decision.stop_loss is not None
                else None
            ),
            "take_profit": (
                float(decision.take_profit)
                if decision.take_profit is not None
                else None
            ),
            "risk_percent": (
                float(decision.risk_percent)
                if decision.risk_percent is not None
                else None
            ),
            "entry_reason": decision.setup_reason,
            "why_win": sample.why_win,
            "why_loss": sample.why_loss,
            "exit_reason": sample.exit_reason,
            "ai_lesson": (
                diagnosis.get("ai_lesson")
                if isinstance(diagnosis, dict)
                else None
            ),
            "management_actions": (
                sample.post_trade_analysis.get("management_actions")
                if isinstance(sample.post_trade_analysis, dict)
                else None
            ),
        }

    return MT5ClosedTradeListResponse(
        account_id=account.id,

        connection_status=(
            account.connection_status
        ),

        last_synced_at=(
            account.last_synced_at
        ),

        trades=[
            closed_trade_response(
                trade,
                learning_enrichment=enrichment_by_ticket.get(
                    trade.position_id
                ),
            )
            for trade in trades
        ],

        count=len(trades),
    )


@router.get(
    "/{account_id}/analytics/trades",
    response_model=MT5TradeAnalyticsResponse,
)
async def get_mt5_trade_analytics(
    account_id: UUID,
    current_user: CurrentUser,
    db: DatabaseSession,
) -> MT5TradeAnalyticsResponse:

    account = await owned_account(
        db,
        user_id=current_user.id,
        account_id=account_id,
    )

    result = await db.execute(
        select(MT5Deal)
        .where(
            MT5Deal.user_id
            == current_user.id,

            MT5Deal.account_id
            == account.id,
        )
        .order_by(
            MT5Deal.executed_at.asc(),
            MT5Deal.deal_ticket.asc(),
        )
    )

    deals = list(
        result.scalars().all()
    )

    closed_trades = reconstruct_closed_trades(
        deals
    )

    analytics = calculate_trade_analytics(
        closed_trades,
        current_balance=(
            float(account.balance)
            if account.balance is not None
            else None
        ),
    )

    return MT5TradeAnalyticsResponse(
        account_id=account.id,

        connection_status=(
            account.connection_status
        ),

        last_synced_at=(
            account.last_synced_at
        ),

        total_trades=(
            analytics.total_trades
        ),

        wins=analytics.wins,
        losses=analytics.losses,

        break_even=(
            analytics.break_even
        ),

        win_rate=(
            analytics.win_rate
        ),

        net_profit=(
            analytics.net_profit
        ),

        winning_profit=(
            analytics.winning_profit
        ),

        losing_profit=(
            analytics.losing_profit
        ),

        average_win=(
            analytics.average_win
        ),

        average_loss=(
            analytics.average_loss
        ),

        profit_factor=(
            analytics.profit_factor
        ),

        commission=(
            analytics.commission
        ),

        swap=analytics.swap,
        fee=analytics.fee,

        trading_costs=(
            analytics.trading_costs
        ),

        starting_balance=(
            analytics.starting_balance
        ),

        ending_balance=(
            analytics.ending_balance
        ),

        maximum_drawdown=(
            analytics.maximum_drawdown
        ),

        maximum_drawdown_percent=(
            analytics.maximum_drawdown_percent
        ),

        balance_curve=[
            MT5BalancePointResponse(
                timestamp=point.timestamp,
                balance=point.balance,
                net_profit=point.net_profit,
                trade_count=point.trade_count,
            )
            for point in analytics.balance_curve
        ],

        daily_performance=[
            MT5DailyPerformanceResponse(
                date=row.date.isoformat(),
                net_profit=row.net_profit,
                trades=row.trades,
                wins=row.wins,
                losses=row.losses,
                ending_balance=(
                    row.ending_balance
                ),
            )
            for row in analytics.daily_performance
        ],
    )


@router.patch(
    "/{account_id}",
    response_model=MT5AccountResponse,
)
async def update_mt5_account(
    account_id: UUID,
    payload: MT5AccountUpdate,
    current_user: CurrentUser,
    db: DatabaseSession,
) -> MT5AccountResponse:
    account = await owned_account(
        db,
        user_id=current_user.id,
        account_id=account_id,
    )

    values = payload.model_dump(
        exclude_unset=True
    )

    ai_trading_was_enabled = account.ai_trading_enabled

    for field_name, value in values.items():
        if isinstance(value, str):
            value = value.strip()
        if field_name in {
            "risk_per_trade_percent",
            "maximum_daily_loss_percent",
        } and value is not None:
            value = _decimal(value)
        setattr(account, field_name, value)

    if (
        "ai_trading_enabled" in values
        and account.ai_trading_enabled != ai_trading_was_enabled
    ):
        now_enabled = account.ai_trading_enabled
        await create_notification(
            db,
            user_id=current_user.id,
            type="AI_RESUMED" if now_enabled else "AI_PAUSED",
            title="AI trading resumed" if now_enabled else "AI trading paused",
            message=(
                f"AI trading {'resumed' if now_enabled else 'paused'} "
                f"for {account.account_name}."
            ),
            metadata={"account_id": str(account.id)},
        )

    await db.commit()
    await db.refresh(account)

    return account_response(account)


@router.post(
    "/{account_id}/connect",
    response_model=MT5AccountResponse,
)
async def connect_mt5_account(
    account_id: UUID,
    payload: MT5ConnectRequest,
    current_user: CurrentUser,
    db: DatabaseSession,
) -> MT5AccountResponse:
    account = await owned_account(
        db,
        user_id=current_user.id,
        account_id=account_id,
    )

    if payload.account_number:
        account_number = payload.account_number
    else:
        try:
            account_number = decrypt_text(
                account.encrypted_account_number
            )
        except EncryptionError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "The saved account number cannot be decrypted. "
                    "Enter the account number again when reconnecting."
                ),
            ) from exc

    try:
        snapshot = (
            await verify_mt5_connection(
                broker_name=account.broker_name,
                server_name=account.server_name,
                account_number=account_number,
                trading_password=(
                    payload.trading_password
                ),
                terminal_path=account.terminal_path,
            )
        )
    except MT5ConnectionError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    if payload.account_number:
        account.encrypted_account_number = (
            encrypt_text(account_number)
        )
        account.account_fingerprint = (
            fingerprint_mt5_account(
                server_name=account.server_name,
                account_number=account_number,
            )
        )

    apply_mt5_snapshot(
        account,
        snapshot,
    )

    try:
        await sync_mt5_position_snapshots(
            db,
            account=account,
            user_id=current_user.id,
            positions=snapshot.positions,
        )

        await sync_mt5_deals(
            db,
            account=account,
            user_id=current_user.id,
            deals=snapshot.deals,
        )

        await db.commit()
        await db.refresh(account)
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "This MT5 account is already saved."
            ),
        ) from exc

    return account_response(account)


@router.post(
    "/{account_id}/disconnect",
    response_model=MT5AccountResponse,
)
async def disconnect_mt5_account(
    account_id: UUID,
    current_user: CurrentUser,
    db: DatabaseSession,
) -> MT5AccountResponse:
    account = await owned_account(
        db,
        user_id=current_user.id,
        account_id=account_id,
    )

    account.connection_status = (
        ConnectionStatus.DISCONNECTED
    )

    await create_notification(
        db,
        user_id=current_user.id,
        type="MT5_DISCONNECTED",
        title="MT5 account disconnected",
        message=f"{account.account_name} ({account.broker_name}) disconnected.",
        metadata={"account_id": str(account.id)},
    )

    await db.commit()
    await db.refresh(account)

    return account_response(account)


@router.delete(
    "/{account_id}",
    response_model=MessageResponse,
)
async def delete_mt5_account(
    account_id: UUID,
    current_user: CurrentUser,
    db: DatabaseSession,
) -> MessageResponse:
    account = await owned_account(
        db,
        user_id=current_user.id,
        account_id=account_id,
    )

    await db.delete(account)
    await db.commit()

    return MessageResponse(
        message="MT5 account removed."
    )
