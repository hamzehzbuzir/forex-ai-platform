from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

SessionFilterV22 = Literal["ALL", "AUTO", "ASIA", "LONDON", "NEW_YORK", "LONDON_NEW_YORK"]
EntrySetupV22 = Literal["PULLBACK_RECLAIM", "BREAKOUT_RETEST", "NONE"]
AllowedSetupV22 = Literal["PULLBACK_RECLAIM", "BREAKOUT_RETEST"]
ExitReasonV22 = Literal[
    "TAKE_PROFIT",
    "STOP_LOSS",
    "BREAKEVEN_STOP",
    "TRAILING_STOP",
    "TREND_INVALIDATION",
    "TIME_EXIT",
]


class StrategyV22AnalysisResponse(BaseModel):
    symbol: str
    timeframe: str
    data_source: str
    mt5_server: str
    instrument_type: str
    market_regime: str
    decision: Literal["BUY", "SELL", "HOLD"]
    candidate_direction: Literal["BUY", "SELL", "NONE"]
    entry_setup: EntrySetupV22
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

    # Full D1->H4->H1->M15->M5 confluence check, observation-only - see
    # app.ai.multi_timeframe_cascade. Never affects decision/threshold_passed.
    cascade_direction: Literal["BUY", "SELL", "NONE"]
    cascade_confidence: float
    cascade_blocking_timeframe: str | None
    cascade_reasons: list[str]


class StrategyV22BacktestRequest(BaseModel):
    symbol: str = Field(default="EURUSD", min_length=3, max_length=30)
    timeframe: str = Field(default="M15", min_length=2, max_length=5)
    candle_count: int = Field(default=5000, ge=600, le=5000)
    warmup_candles: int = Field(default=300, ge=120, le=1000)
    minimum_confidence: float = Field(default=74.0, ge=50.0, le=95.0)

    allowed_setups: list[AllowedSetupV22] = Field(default_factory=lambda: ["PULLBACK_RECLAIM"])
    spread_points: float | None = Field(default=None, ge=0.0, le=5000.0)
    slippage_points: float = Field(default=2.0, ge=0.0, le=500.0)
    commission_r: float = Field(default=0.02, ge=0.0, le=1.0)
    swap_r_per_candle: float = Field(default=0.0, ge=0.0, le=0.20)
    session_filter: SessionFilterV22 = "LONDON_NEW_YORK"

    take_profit_rr: float = Field(default=1.50, ge=0.5, le=5.0)
    max_holding_candles: int = Field(default=16, ge=2, le=200)
    stop_atr_floor: float = Field(default=1.20, ge=0.5, le=5.0)
    stop_atr_ceiling: float = Field(default=1.90, ge=0.75, le=6.0)
    swing_buffer_atr: float = Field(default=0.10, ge=0.0, le=1.0)

    enable_break_even: bool = True
    break_even_trigger_r: float = Field(default=0.75, ge=0.25, le=3.0)
    break_even_lock_r: float = Field(default=0.04, ge=0.0, le=0.50)
    enable_trailing: bool = True
    trailing_trigger_r: float = Field(default=1.10, ge=0.5, le=4.0)
    trailing_distance_r: float = Field(default=0.60, ge=0.2, le=2.0)
    enable_trend_invalidation: bool = True
    invalidation_min_candles: int = Field(default=3, ge=1, le=50)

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
        if normalized not in {"M1", "M5", "M15", "M30", "H1", "H4", "D1"}:
            raise ValueError("Supported timeframes: M1, M5, M15, M30, H1, H4, D1.")
        return normalized

    @field_validator("allowed_setups")
    @classmethod
    def validate_setups(cls, value: list[AllowedSetupV22]) -> list[AllowedSetupV22]:
        unique = list(dict.fromkeys(value))
        if not unique:
            raise ValueError("At least one allowed setup is required.")
        return unique

    @model_validator(mode="after")
    def validate_ranges(self) -> StrategyV22BacktestRequest:
        if self.stop_atr_floor >= self.stop_atr_ceiling:
            raise ValueError("stop_atr_floor must be lower than stop_atr_ceiling.")
        if self.warmup_candles >= self.candle_count:
            raise ValueError("warmup_candles must be lower than candle_count.")
        if self.enable_trailing and self.trailing_trigger_r >= self.take_profit_rr:
            raise ValueError("trailing_trigger_r must be lower than take_profit_rr.")
        if self.break_even_lock_r >= self.break_even_trigger_r:
            raise ValueError("break_even_lock_r must be lower than break_even_trigger_r.")
        return self


class StrategyV22Trade(BaseModel):
    number: int
    direction: Literal["BUY", "SELL"]
    entry_setup: AllowedSetupV22
    market_regime: str
    confidence: float
    higher_timeframe_alignment: float
    signal_at: datetime
    entry_at: datetime
    exit_at: datetime
    raw_entry_price: float
    entry_price: float
    initial_stop_loss: float
    final_stop_loss: float
    take_profit: float
    raw_exit_price: float
    exit_price: float
    stop_distance_atr: float
    exit_reason: ExitReasonV22
    holding_candles: int
    gross_result_r: float
    execution_cost_r: float
    commission_r: float
    swap_r: float
    total_cost_r: float
    net_result_r: float
    maximum_favorable_excursion_r: float
    maximum_adverse_excursion_r: float
    break_even_activated: bool
    trailing_activated: bool
    same_candle_collision: bool = False


class StrategyV22Metrics(BaseModel):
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


class DiagnosticRowV22(BaseModel):
    key: str
    trades: int
    wins: int
    losses: int
    win_rate: float
    net_r: float
    profit_factor: float | None


class StrategyV22BacktestResponse(BaseModel):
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
    spread_source: Literal["CONFIGURED", "CURRENT_MT5_SNAPSHOT", "FALLBACK"]
    point_size: float
    digits: int
    minimum_confidence: float
    allowed_setups: list[AllowedSetupV22]
    take_profit_rr: float
    max_holding_candles: int
    session_filter: SessionFilterV22
    metrics: StrategyV22Metrics
    by_direction: list[DiagnosticRowV22]
    by_entry_setup: list[DiagnosticRowV22]
    by_exit_reason: list[DiagnosticRowV22]
    eligible_for_walk_forward: bool
    approved_for_demo: bool
    mode: Literal["BACKTEST_ONLY"]
    generated_at: datetime
    trades: list[StrategyV22Trade]
    warnings: list[str]
