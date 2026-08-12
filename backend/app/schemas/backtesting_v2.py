from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.backtesting import BacktestRequest


SessionFilter = Literal[
    "ALL",
    "ASIA",
    "LONDON",
    "NEW_YORK",
    "LONDON_NEW_YORK",
]

BacktestV2ExitReason = Literal[
    "TAKE_PROFIT",
    "STOP_LOSS",
    "TIME_EXIT",
]


class BacktestV2Request(BacktestRequest):
    """Cost-aware historical backtest settings."""

    spread_points: float | None = Field(
        default=None,
        ge=0.0,
        le=5000.0,
        description=(
            "Historical spread in MT5 points. When omitted, the current "
            "broker spread snapshot is used; a conservative fallback is "
            "used if the terminal reports zero."
        ),
    )
    slippage_points: float = Field(
        default=3.0,
        ge=0.0,
        le=500.0,
    )
    commission_r: float = Field(
        default=0.02,
        ge=0.0,
        le=1.0,
        description="Round-turn commission expressed in R per trade.",
    )
    swap_r_per_candle: float = Field(
        default=0.0,
        ge=0.0,
        le=0.20,
    )
    session_filter: SessionFilter = "ALL"
    minimum_atr_percent: float = Field(
        default=0.0,
        ge=0.0,
        le=10.0,
    )
    maximum_atr_percent: float = Field(
        default=10.0,
        gt=0.0,
        le=25.0,
    )

    @model_validator(mode="after")
    def validate_atr_range(self) -> "BacktestV2Request":
        if self.minimum_atr_percent >= self.maximum_atr_percent:
            raise ValueError(
                "minimum_atr_percent must be lower than "
                "maximum_atr_percent."
            )
        return self


class BacktestV2Trade(BaseModel):
    number: int
    direction: Literal["BUY", "SELL"]
    confidence: float
    signal_at: datetime
    entry_at: datetime
    exit_at: datetime
    raw_entry_price: float
    entry_price: float
    stop_loss: float
    take_profit: float
    raw_exit_price: float
    exit_price: float
    exit_reason: BacktestV2ExitReason
    holding_candles: int
    atr_percent: float
    gross_result_r: float
    execution_cost_r: float
    commission_r: float
    swap_r: float
    total_cost_r: float
    net_result_r: float
    same_candle_collision: bool = False


class BacktestV2Metrics(BaseModel):
    total_trades: int
    wins: int
    losses: int
    breakeven: int
    win_rate: float
    average_r: float
    gross_net_r: float
    total_cost_r: float
    net_r: float
    gross_profit_r: float
    gross_loss_r: float
    profit_factor: float | None
    maximum_drawdown_r: float
    maximum_consecutive_losses: int
    basic_metrics_passed: bool


class BacktestV2Response(BaseModel):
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
    filtered_by_session: int
    filtered_by_volatility: int

    point_size: float
    digits: int
    broker_spread_snapshot_points: float
    effective_spread_points: float
    slippage_points: float
    commission_r: float
    swap_r_per_candle: float

    minimum_confidence: float
    stop_atr_multiplier: float
    take_profit_rr: float
    max_holding_candles: int
    session_filter: SessionFilter
    minimum_atr_percent: float
    maximum_atr_percent: float

    metrics: BacktestV2Metrics
    approved_for_demo: bool
    mode: Literal["BACKTEST_ONLY"]
    generated_at: datetime
    trades: list[BacktestV2Trade]
    warnings: list[str]


class BacktestParameters(BaseModel):
    minimum_confidence: float
    stop_atr_multiplier: float
    take_profit_rr: float
    max_holding_candles: int
    session_filter: SessionFilter


class OptimizationRequest(BaseModel):
    symbol: str = Field(default="XAUUSD", min_length=3, max_length=20)
    timeframe: str = Field(default="M15", min_length=2, max_length=5)
    candle_count: int = Field(default=2000, ge=600, le=5000)
    warmup_candles: int = Field(default=60, ge=60, le=300)

    spread_points: float | None = Field(default=None, ge=0.0, le=5000.0)
    slippage_points: float = Field(default=3.0, ge=0.0, le=500.0)
    commission_r: float = Field(default=0.02, ge=0.0, le=1.0)
    swap_r_per_candle: float = Field(default=0.0, ge=0.0, le=0.20)
    minimum_atr_percent: float = Field(default=0.0, ge=0.0, le=10.0)
    maximum_atr_percent: float = Field(default=10.0, gt=0.0, le=25.0)

    confidence_values: list[float] = Field(default=[70.0, 75.0, 80.0])
    stop_atr_values: list[float] = Field(default=[1.25, 1.5, 1.75])
    take_profit_rr_values: list[float] = Field(default=[1.5, 2.0, 2.5])
    max_holding_values: list[int] = Field(default=[12, 16])
    session_values: list[SessionFilter] = Field(default=["ALL"])

    minimum_trades: int = Field(default=25, ge=5, le=500)
    top_n: int = Field(default=10, ge=1, le=25)
    max_combinations: int = Field(default=120, ge=1, le=500)

    @field_validator("symbol")
    @classmethod
    def normalize_symbol(cls, value: str) -> str:
        normalized = value.strip().upper()
        if not normalized:
            raise ValueError("Symbol is required.")
        return normalized

    @field_validator("timeframe")
    @classmethod
    def normalize_timeframe(cls, value: str) -> str:
        normalized = value.strip().upper()
        allowed = {"M1", "M5", "M15", "M30", "H1", "H4", "D1"}
        if normalized not in allowed:
            raise ValueError(
                "Supported timeframes: M1, M5, M15, M30, H1, H4, D1."
            )
        return normalized

    @field_validator("confidence_values")
    @classmethod
    def validate_confidences(cls, values: list[float]) -> list[float]:
        normalized = sorted({round(float(value), 4) for value in values})
        if not normalized or any(value < 50.0 or value > 95.0 for value in normalized):
            raise ValueError("confidence_values must be between 50 and 95.")
        return normalized

    @field_validator("stop_atr_values")
    @classmethod
    def validate_stops(cls, values: list[float]) -> list[float]:
        normalized = sorted({round(float(value), 4) for value in values})
        if not normalized or any(value < 0.5 or value > 5.0 for value in normalized):
            raise ValueError("stop_atr_values must be between 0.5 and 5.0.")
        return normalized

    @field_validator("take_profit_rr_values")
    @classmethod
    def validate_targets(cls, values: list[float]) -> list[float]:
        normalized = sorted({round(float(value), 4) for value in values})
        if not normalized or any(value < 0.5 or value > 5.0 for value in normalized):
            raise ValueError(
                "take_profit_rr_values must be between 0.5 and 5.0."
            )
        return normalized

    @field_validator("max_holding_values")
    @classmethod
    def validate_holding(cls, values: list[int]) -> list[int]:
        normalized = sorted({int(value) for value in values})
        if not normalized or any(value < 1 or value > 200 for value in normalized):
            raise ValueError("max_holding_values must be between 1 and 200.")
        return normalized

    @field_validator("session_values")
    @classmethod
    def validate_sessions(cls, values: list[SessionFilter]) -> list[SessionFilter]:
        normalized = list(dict.fromkeys(values))
        if not normalized:
            raise ValueError("session_values cannot be empty.")
        return normalized

    @model_validator(mode="after")
    def validate_request(self) -> "OptimizationRequest":
        if self.minimum_atr_percent >= self.maximum_atr_percent:
            raise ValueError(
                "minimum_atr_percent must be lower than "
                "maximum_atr_percent."
            )

        combinations = (
            len(self.confidence_values)
            * len(self.stop_atr_values)
            * len(self.take_profit_rr_values)
            * len(self.max_holding_values)
            * len(self.session_values)
        )
        if combinations > self.max_combinations:
            raise ValueError(
                f"Parameter grid has {combinations} combinations, "
                f"above max_combinations={self.max_combinations}."
            )
        return self


class OptimizationCandidate(BaseModel):
    rank: int
    parameters: BacktestParameters
    score: float
    minimum_trades_passed: bool
    metrics: BacktestV2Metrics


class OptimizationResponse(BaseModel):
    symbol: str
    timeframe: str
    candles_loaded: int
    combinations_tested: int
    point_size: float
    broker_spread_snapshot_points: float
    effective_spread_points: float
    best_candidate: OptimizationCandidate | None
    candidates: list[OptimizationCandidate]
    generated_at: datetime
    approved_for_demo: bool
    mode: Literal["BACKTEST_OPTIMIZATION_ONLY"]
    warnings: list[str]


class WalkForwardRequest(OptimizationRequest):
    candle_count: int = Field(default=3000, ge=1000, le=5000)
    folds: int = Field(default=3, ge=2, le=6)
    initial_training_fraction: float = Field(default=0.55, ge=0.40, le=0.75)
    minimum_test_candles: int = Field(default=180, ge=100, le=1000)


class WalkForwardFold(BaseModel):
    fold: int
    training_first_candle_at: datetime
    training_last_candle_at: datetime
    testing_first_candle_at: datetime
    testing_last_candle_at: datetime
    training_candles: int
    testing_candles: int
    best_parameters: BacktestParameters
    training_score: float
    training_metrics: BacktestV2Metrics
    testing_metrics: BacktestV2Metrics
    testing_passed: bool


class WalkForwardResponse(BaseModel):
    symbol: str
    timeframe: str
    candles_loaded: int
    folds_requested: int
    folds_completed: int
    profitable_folds: int
    stability_rate: float
    aggregate_test_metrics: BacktestV2Metrics
    fold_results: list[WalkForwardFold]
    walk_forward_passed: bool
    eligible_for_demo_review: bool
    approved_for_demo: bool
    mode: Literal["WALK_FORWARD_BACKTEST_ONLY"]
    generated_at: datetime
    warnings: list[str]
