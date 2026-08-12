from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator


BacktestDirection = Literal[
    "BUY",
    "SELL",
]

BacktestExitReason = Literal[
    "TAKE_PROFIT",
    "STOP_LOSS",
    "TIME_EXIT",
]


class BacktestRequest(BaseModel):
    symbol: str = Field(
        default="XAUUSD",
        min_length=3,
        max_length=20,
    )
    timeframe: str = Field(
        default="M15",
        min_length=2,
        max_length=5,
    )
    candle_count: int = Field(
        default=1000,
        ge=200,
        le=5000,
    )
    minimum_confidence: float = Field(
        default=70.0,
        ge=50.0,
        le=95.0,
    )
    warmup_candles: int = Field(
        default=60,
        ge=60,
        le=300,
    )
    stop_atr_multiplier: float = Field(
        default=1.5,
        ge=0.5,
        le=5.0,
    )
    take_profit_rr: float = Field(
        default=2.0,
        ge=0.5,
        le=5.0,
    )
    max_holding_candles: int = Field(
        default=16,
        ge=1,
        le=200,
    )

    @field_validator("symbol")
    @classmethod
    def normalize_symbol(
        cls,
        value: str,
    ) -> str:
        normalized = value.strip().upper()
        if not normalized:
            raise ValueError(
                "Symbol is required."
            )
        return normalized

    @field_validator("timeframe")
    @classmethod
    def normalize_timeframe(
        cls,
        value: str,
    ) -> str:
        normalized = value.strip().upper()
        allowed = {
            "M1",
            "M5",
            "M15",
            "M30",
            "H1",
            "H4",
            "D1",
        }

        if normalized not in allowed:
            raise ValueError(
                "Supported timeframes: "
                "M1, M5, M15, M30, H1, H4, D1."
            )

        return normalized


class BacktestTrade(BaseModel):
    number: int
    direction: BacktestDirection
    confidence: float
    signal_at: datetime
    entry_at: datetime
    exit_at: datetime
    entry_price: float
    stop_loss: float
    take_profit: float
    exit_price: float
    exit_reason: BacktestExitReason
    holding_candles: int
    result_r: float
    same_candle_collision: bool = False


class BacktestResponse(BaseModel):
    symbol: str
    timeframe: str
    data_source: str
    mt5_server: str
    engine_version: str

    first_candle_at: datetime
    last_candle_at: datetime
    candles_loaded: int
    signals_evaluated: int
    qualified_signals: int

    total_trades: int
    wins: int
    losses: int
    breakeven: int
    win_rate: float
    average_r: float
    net_r: float
    gross_profit_r: float
    gross_loss_r: float
    profit_factor: float | None
    maximum_drawdown_r: float
    maximum_consecutive_losses: int

    minimum_confidence: float
    stop_atr_multiplier: float
    take_profit_rr: float
    max_holding_candles: int

    basic_metrics_passed: bool
    approved_for_demo: bool
    mode: Literal["BACKTEST_ONLY"]
    generated_at: datetime

    trades: list[BacktestTrade]
    warnings: list[str]
