from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

SessionFilterV21 = Literal[
    "ALL",
    "AUTO",
    "ASIA",
    "LONDON",
    "NEW_YORK",
    "LONDON_NEW_YORK",
]
EntrySetupV21 = Literal["BREAKOUT", "PULLBACK", "NONE"]
ExitReasonV21 = Literal["TAKE_PROFIT", "STOP_LOSS", "TIME_EXIT"]


class StrategyV21AnalysisResponse(BaseModel):
    symbol: str
    timeframe: str
    data_source: str
    mt5_server: str
    instrument_type: str
    market_regime: str
    decision: Literal["BUY", "SELL", "HOLD"]
    candidate_direction: Literal["BUY", "SELL", "NONE"]
    entry_setup: EntrySetupV21
    confidence: float
    minimum_confidence: float
    threshold_passed: bool
    higher_timeframe_alignment: float
    context_timeframes_used: list[str]
    context_scores: dict[str, float]
    session_filter_passed: bool
    effective_session: str
    spread_filter_passed: bool | None
    spread_atr_ratio: float
    engine_version: str
    allowed_to_trade: bool
    mode: Literal["ANALYSIS_ONLY"]
    latest_candle_at: datetime
    indicators: dict[str, float]
    strategy_scores: dict[str, float]
    reasons: list[str]
    rejection_codes: list[str]
    warnings: list[str]
    learning_ready: bool
    learning_snapshot: dict[str, Any]


class StrategyV21BacktestRequest(BaseModel):
    symbol: str = Field(default="EURUSD", min_length=3, max_length=30)
    timeframe: str = Field(default="M15", min_length=2, max_length=5)
    candle_count: int = Field(default=5000, ge=600, le=5000)
    warmup_candles: int = Field(default=300, ge=120, le=1000)
    minimum_confidence: float = Field(default=72.0, ge=50.0, le=95.0)

    spread_points: float | None = Field(default=None, ge=0.0, le=5000.0)
    slippage_points: float = Field(default=3.0, ge=0.0, le=500.0)
    commission_r: float = Field(default=0.02, ge=0.0, le=1.0)
    swap_r_per_candle: float = Field(default=0.0, ge=0.0, le=0.20)

    session_filter: SessionFilterV21 = "AUTO"
    take_profit_rr: float = Field(default=1.80, ge=0.5, le=5.0)
    max_holding_candles: int = Field(default=24, ge=1, le=200)
    stop_atr_floor: float = Field(default=1.25, ge=0.5, le=5.0)
    stop_atr_ceiling: float = Field(default=2.25, ge=0.75, le=6.0)
    swing_buffer_atr: float = Field(default=0.15, ge=0.0, le=1.0)

    cooldown_candles_after_loss: int = Field(default=4, ge=0, le=100)
    pause_after_consecutive_losses: int = Field(default=3, ge=1, le=20)
    loss_streak_pause_candles: int = Field(default=16, ge=0, le=300)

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
            raise ValueError("Supported timeframes: M1, M5, M15, M30, H1, H4, D1.")
        return normalized

    @model_validator(mode="after")
    def validate_ranges(self) -> "StrategyV21BacktestRequest":
        if self.stop_atr_floor >= self.stop_atr_ceiling:
            raise ValueError("stop_atr_floor must be lower than stop_atr_ceiling.")
        if self.warmup_candles >= self.candle_count:
            raise ValueError("warmup_candles must be lower than candle_count.")
        return self


class StrategyV21Trade(BaseModel):
    number: int
    direction: Literal["BUY", "SELL"]
    entry_setup: Literal["BREAKOUT", "PULLBACK"]
    market_regime: str
    confidence: float
    higher_timeframe_alignment: float
    signal_at: datetime
    entry_at: datetime
    exit_at: datetime
    raw_entry_price: float
    entry_price: float
    stop_loss: float
    take_profit: float
    raw_exit_price: float
    exit_price: float
    stop_distance_atr: float
    exit_reason: ExitReasonV21
    holding_candles: int
    gross_result_r: float
    execution_cost_r: float
    commission_r: float
    swap_r: float
    total_cost_r: float
    net_result_r: float
    same_candle_collision: bool = False


class StrategyV21Metrics(BaseModel):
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


class DiagnosticRowV21(BaseModel):
    key: str
    trades: int
    wins: int
    losses: int
    win_rate: float
    net_r: float
    profit_factor: float | None


class StrategyV21BacktestResponse(BaseModel):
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
    rejected_signals: int
    rejection_counts: dict[str, int]
    regime_counts: dict[str, int]
    setup_counts: dict[str, int]
    effective_spread_points: float
    point_size: float
    digits: int
    minimum_confidence: float
    take_profit_rr: float
    max_holding_candles: int
    stop_atr_floor: float
    stop_atr_ceiling: float
    session_filter: SessionFilterV21
    metrics: StrategyV21Metrics
    by_direction: list[DiagnosticRowV21]
    by_entry_setup: list[DiagnosticRowV21]
    by_exit_reason: list[DiagnosticRowV21]
    eligible_for_walk_forward: bool
    approved_for_demo: bool
    mode: Literal["BACKTEST_ONLY"]
    generated_at: datetime
    trades: list[StrategyV21Trade]
    warnings: list[str]
