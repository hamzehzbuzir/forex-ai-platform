from datetime import datetime
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
)

from app.core.enums import (
    ConnectionStatus,
    TradingMode,
)
from app.core.trading_limits import (
    MAXIMUM_OPEN_TRADES_PER_ACCOUNT,
    MINIMUM_OPEN_TRADES_PER_ACCOUNT,
)


class MT5AccountCreate(BaseModel):
    account_name: str = Field(
        min_length=2,
        max_length=120,
    )
    broker_name: str = Field(
        min_length=2,
        max_length=160,
    )
    server_name: str = Field(
        min_length=2,
        max_length=160,
    )
    account_number: str = Field(
        min_length=3,
        max_length=40,
        pattern=r"^\d+$",
    )
    trading_mode: TradingMode = TradingMode.DEMO

    maximum_open_trades: int = Field(
        default=1,
        ge=MINIMUM_OPEN_TRADES_PER_ACCOUNT,
        le=MAXIMUM_OPEN_TRADES_PER_ACCOUNT,
    )

    risk_per_trade_percent: float = Field(
        default=0.25,
        ge=0.25,
        le=1.0,
        multiple_of=0.25,
    )

    maximum_daily_loss_percent: float = Field(
        default=2.0,
        ge=1.0,
        le=10.0,
        multiple_of=0.5,
    )

    ai_trading_enabled: bool = False

    trading_password: str = Field(
        min_length=1,
        max_length=256,
    )


class MT5AccountUpdate(BaseModel):
    account_name: str | None = Field(
        default=None,
        min_length=2,
        max_length=120,
    )
    broker_name: str | None = Field(
        default=None,
        min_length=2,
        max_length=160,
    )
    server_name: str | None = Field(
        default=None,
        min_length=2,
        max_length=160,
    )
    trading_mode: TradingMode | None = None

    maximum_open_trades: int | None = Field(
        default=None,
        ge=MINIMUM_OPEN_TRADES_PER_ACCOUNT,
        le=MAXIMUM_OPEN_TRADES_PER_ACCOUNT,
    )

    risk_per_trade_percent: float | None = Field(
        default=None,
        ge=0.25,
        le=1.0,
        multiple_of=0.25,
    )

    maximum_daily_loss_percent: float | None = Field(
        default=None,
        ge=1.0,
        le=10.0,
        multiple_of=0.5,
    )

    ai_trading_enabled: bool | None = None

    terminal_path: str | None = Field(
        default=None,
        max_length=500,
    )


class MT5ConnectRequest(BaseModel):
    trading_password: str = Field(
        min_length=1,
        max_length=256,
    )
    account_number: str | None = Field(
        default=None,
        min_length=3,
        max_length=40,
        pattern=r"^\d+$",
    )


class MT5AccountResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    account_name: str
    broker_name: str
    server_name: str
    masked_account_number: str
    trading_mode: TradingMode
    connection_status: ConnectionStatus
    maximum_open_trades: int
    risk_per_trade_percent: float
    maximum_daily_loss_percent: float
    ai_trading_enabled: bool
    created_at: datetime
    updated_at: datetime
    last_connected_at: datetime | None

    broker_company: str | None = None
    currency: str | None = None
    leverage: int | None = None

    balance: float | None = None
    equity: float | None = None
    profit: float | None = None

    margin: float | None = None
    margin_free: float | None = None
    margin_level: float | None = None

    trade_allowed: bool | None = None
    trade_expert: bool | None = None

    positions_count: int | None = None
    orders_count: int | None = None

    last_synced_at: datetime | None = None

    terminal_path: str | None = None


class MT5AccountDetailResponse(
    MT5AccountResponse
):
    account_number: str


class MT5PositionResponse(BaseModel):
    ticket: int
    identifier: int | None = None
    magic: int | None = None
    reason: int | None = None

    symbol: str
    side: str
    volume: float

    entry_price: float
    current_price: float
    stop_loss: float | None = None
    take_profit: float | None = None

    profit: float
    swap: float

    comment: str | None = None
    external_id: str | None = None

    opened_at: datetime
    broker_updated_at: datetime | None = None
    captured_at: datetime


class MT5PositionListResponse(BaseModel):
    account_id: UUID
    connection_status: ConnectionStatus
    last_synced_at: datetime | None = None
    positions: list[MT5PositionResponse]
    count: int


class MT5DealResponse(BaseModel):
    deal_ticket: int
    order_ticket: int | None = None
    position_id: int | None = None
    time_msc: int | None = None

    deal_type: int
    entry_type: int

    magic: int | None = None
    reason: int | None = None

    symbol: str | None = None

    volume: float
    price: float

    commission: float
    swap: float
    profit: float
    fee: float

    comment: str | None = None
    external_id: str | None = None

    executed_at: datetime
    captured_at: datetime


class MT5DealListResponse(BaseModel):
    account_id: UUID
    connection_status: ConnectionStatus
    last_synced_at: datetime | None = None
    deals: list[MT5DealResponse]
    count: int


class MT5ClosedTradeResponse(BaseModel):
    position_id: int
    symbol: str
    side: str

    volume: float

    average_entry_price: float
    average_exit_price: float

    opened_at: datetime
    closed_at: datetime

    gross_profit: float
    commission: float
    swap: float
    fee: float
    net_profit: float

    deal_tickets: list[int]
    close_deal_tickets: list[int]

    # AI learning-sample enrichment (optional - only present once the
    # runner has produced a matching AILearningSample for this ticket).
    # Sourced from AITradeDecision + AILearningSample, joined on
    # mt5_position_ticket. None of these fields exist on the broker deal
    # data itself, so they are always optional.
    strategy: str | None = None
    stop_loss: float | None = None
    take_profit: float | None = None
    risk_percent: float | None = None
    entry_reason: str | None = None

    why_win: str | None = None
    why_loss: str | None = None
    exit_reason: str | None = None
    ai_lesson: str | None = None

    management_actions: list[dict] | None = None


class MT5ClosedTradeListResponse(BaseModel):
    account_id: UUID
    connection_status: ConnectionStatus
    last_synced_at: datetime | None = None

    trades: list[MT5ClosedTradeResponse]
    count: int


class MT5BalancePointResponse(BaseModel):
    timestamp: datetime
    balance: float
    net_profit: float | None = None
    trade_count: int


class MT5DailyPerformanceResponse(BaseModel):
    date: str
    net_profit: float
    trades: int
    wins: int
    losses: int
    ending_balance: float | None = None


class MT5TradeAnalyticsResponse(BaseModel):
    account_id: UUID
    connection_status: ConnectionStatus
    last_synced_at: datetime | None = None

    total_trades: int

    wins: int
    losses: int
    break_even: int

    win_rate: float | None = None

    net_profit: float

    winning_profit: float
    losing_profit: float

    average_win: float | None = None
    average_loss: float | None = None

    profit_factor: float | None = None

    commission: float
    swap: float
    fee: float
    trading_costs: float

    starting_balance: float | None = None
    ending_balance: float | None = None
    maximum_drawdown: float
    maximum_drawdown_percent: float | None = None

    balance_curve: list[MT5BalancePointResponse]
    daily_performance: list[MT5DailyPerformanceResponse]


class MT5AccountListResponse(BaseModel):
    accounts: list[MT5AccountResponse]
    used: int
    limit: int
