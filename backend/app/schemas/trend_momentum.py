from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

SessionFilterTM = Literal["ALL", "AUTO", "ASIA", "LONDON", "NEW_YORK", "LONDON_NEW_YORK"]
DirectionFilterTM = Literal["BUY", "SELL"]
TradeSessionTM = Literal["ASIA", "LONDON", "OVERLAP", "NEW_YORK", "OFF_HOURS"]
ExitModeTM = Literal["FIXED_RR", "ATR_TRAIL", "HYBRID"]
ExitReasonTM = Literal[
    "TAKE_PROFIT",
    "STOP_LOSS",
    "BREAKEVEN_STOP",
    "TRAILING_STOP",
    "TREND_INVALIDATION",
    "TIME_EXIT",
]


class TrendMomentumAnalysisResponse(BaseModel):
    symbol: str
    timeframe: str
    data_source: str
    mt5_server: str
    instrument_type: str
    market_regime: str
    decision: Literal["BUY", "SELL", "HOLD"]
    candidate_direction: Literal["BUY", "SELL", "NONE"]
    confidence: float
    minimum_confidence: float
    threshold_passed: bool
    breakout_lookback: int
    breakout_level: float | None
    breakout_distance_atr: float
    h1_trend: Literal["BUY", "SELL", "NEUTRAL"]
    h4_trend: Literal["BUY", "SELL", "NEUTRAL"]
    primary_trend: Literal["BUY", "SELL", "NEUTRAL"]
    session_filter_passed: bool
    effective_session: str
    spread_filter_passed: bool | None
    spread_atr_ratio: float
    engine_version: str
    allowed_to_trade: bool
    mode: Literal["ANALYSIS_ONLY"]
    latest_candle_at: datetime
    indicators: dict[str, float]
    reasons: list[str]
    rejection_codes: list[str]
    warnings: list[str]
    learning_ready: bool
    learning_snapshot: dict[str, object]


class TrendMomentumBacktestRequest(BaseModel):
    symbol: str = Field(default="EURUSD", min_length=3, max_length=30)
    timeframe: str = Field(default="M15", min_length=2, max_length=5)
    candle_count: int = Field(default=5000, ge=1500, le=100000)
    warmup_candles: int = Field(default=1000, ge=800, le=50000)
    allowed_directions: list[DirectionFilterTM] = Field(
        default_factory=lambda: ["BUY", "SELL"]
    )
    allowed_sessions: list[TradeSessionTM] = Field(
        default_factory=lambda: ["LONDON", "OVERLAP", "NEW_YORK"]
    )

    minimum_confidence: float = Field(default=70.0, ge=50.0, le=95.0)
    breakout_lookback: int = Field(default=20, ge=10, le=100)
    breakout_buffer_atr: float = Field(default=0.03, ge=0.0, le=0.50)
    adx_minimum: float = Field(default=20.0, ge=10.0, le=50.0)
    minimum_body_atr: float = Field(default=0.22, ge=0.05, le=2.0)
    minimum_efficiency_ratio: float = Field(default=0.20, ge=0.05, le=0.90)
    maximum_spread_atr_ratio: float = Field(default=0.15, ge=0.01, le=1.0)

    spread_points: float | None = Field(default=None, ge=0.0, le=100000.0)
    slippage_points: float = Field(default=2.0, ge=0.0, le=500.0)
    commission_r: float = Field(default=0.02, ge=0.0, le=1.0)
    swap_r_per_candle: float = Field(default=0.0, ge=0.0, le=0.20)

    session_filter: SessionFilterTM = "LONDON_NEW_YORK"
    exit_mode: ExitModeTM = "HYBRID"
    stop_atr_multiplier: float = Field(default=1.80, ge=0.75, le=5.0)
    maximum_stop_atr: float = Field(default=2.60, ge=1.0, le=8.0)
    swing_lookback: int = Field(default=10, ge=3, le=50)
    swing_buffer_atr: float = Field(default=0.10, ge=0.0, le=1.0)
    take_profit_rr: float = Field(default=2.25, ge=0.5, le=8.0)
    max_holding_candles: int = Field(default=32, ge=2, le=300)

    enable_break_even: bool = True
    break_even_trigger_r: float = Field(default=1.0, ge=0.25, le=5.0)
    break_even_lock_r: float = Field(default=0.05, ge=0.0, le=1.0)
    trailing_trigger_r: float = Field(default=1.35, ge=0.25, le=8.0)
    trailing_atr_multiplier: float = Field(default=1.20, ge=0.25, le=5.0)
    enable_trend_invalidation: bool = True

    cooldown_candles_after_trade: int = Field(default=2, ge=0, le=100)
    cooldown_candles_after_loss: int = Field(default=6, ge=0, le=100)
    pause_after_consecutive_losses: int = Field(default=3, ge=1, le=20)
    loss_streak_pause_candles: int = Field(default=24, ge=0, le=500)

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
        if normalized not in {"M5", "M15", "M30"}:
            raise ValueError("TREND_MOMENTUM_MTF_V1 supports M5, M15, and M30.")
        return normalized

    @field_validator("allowed_directions")
    @classmethod
    def normalize_allowed_directions(
        cls, values: list[DirectionFilterTM]
    ) -> list[DirectionFilterTM]:
        normalized = list(dict.fromkeys(values))
        if not normalized:
            raise ValueError("allowed_directions cannot be empty.")
        return normalized

    @field_validator("allowed_sessions")
    @classmethod
    def normalize_allowed_sessions(
        cls, values: list[TradeSessionTM]
    ) -> list[TradeSessionTM]:
        normalized = list(dict.fromkeys(values))
        if not normalized:
            raise ValueError("allowed_sessions cannot be empty.")
        return normalized

    @model_validator(mode="after")
    def validate_ranges(self) -> "TrendMomentumBacktestRequest":
        if self.warmup_candles >= self.candle_count:
            raise ValueError("warmup_candles must be lower than candle_count.")
        if self.maximum_stop_atr <= self.stop_atr_multiplier:
            raise ValueError("maximum_stop_atr must be greater than stop_atr_multiplier.")
        if self.exit_mode == "ATR_TRAIL" and self.trailing_trigger_r <= 0.0:
            raise ValueError("ATR_TRAIL requires a positive trailing_trigger_r.")
        return self


class TrendMomentumTrade(BaseModel):
    number: int
    direction: Literal["BUY", "SELL"]
    setup: Literal["DONCHIAN_BREAKOUT"]
    confidence: float
    signal_at: datetime
    entry_at: datetime
    exit_at: datetime
    session: str
    raw_entry_price: float
    entry_price: float
    initial_stop_loss: float
    final_stop_loss: float
    take_profit: float | None
    raw_exit_price: float
    exit_price: float
    exit_reason: ExitReasonTM
    holding_candles: int
    stop_distance_atr: float
    gross_result_r: float
    execution_cost_r: float
    commission_r: float
    swap_r: float
    total_cost_r: float
    net_result_r: float
    maximum_favorable_excursion_r: float
    maximum_adverse_excursion_r: float
    same_candle_collision: bool = False


class TrendMomentumMetrics(BaseModel):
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


class TrendMomentumDiagnosticRow(BaseModel):
    key: str
    trades: int
    wins: int
    losses: int
    win_rate: float
    net_r: float
    profit_factor: float | None


class TrendMomentumBacktestResponse(BaseModel):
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
    effective_spread_points: float
    spread_source: Literal["CONFIGURED", "CURRENT_MT5", "FALLBACK"]
    point_size: float
    digits: int
    allowed_directions: list[DirectionFilterTM]
    allowed_sessions: list[TradeSessionTM]
    minimum_confidence: float
    breakout_lookback: int
    session_filter: SessionFilterTM
    exit_mode: ExitModeTM
    metrics: TrendMomentumMetrics
    by_direction: list[TrendMomentumDiagnosticRow]
    by_exit_reason: list[TrendMomentumDiagnosticRow]
    by_session: list[TrendMomentumDiagnosticRow]
    eligible_for_walk_forward: bool
    approved_for_demo: bool
    mode: Literal["BACKTEST_ONLY"]
    generated_at: datetime
    trades: list[TrendMomentumTrade]
    warnings: list[str]
