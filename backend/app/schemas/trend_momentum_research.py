from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.trend_momentum import (
    DirectionFilterTM,
    ExitModeTM,
    SessionFilterTM,
    TradeSessionTM,
    TrendMomentumDiagnosticRow,
    TrendMomentumMetrics,
)


class TrendMomentumResearchRequest(BaseModel):
    symbol: str = Field(default="EURUSD", min_length=3, max_length=30)
    timeframe: str = Field(default="M15", min_length=2, max_length=5)
    candle_count: int = Field(default=50000, ge=5000, le=100000)
    warmup_candles: int = Field(default=5000, ge=800, le=50000)
    snapshot_id: str | None = Field(default=None, max_length=180)
    save_snapshot: bool = True
    allowed_directions: list[DirectionFilterTM] = Field(
        default_factory=lambda: ["BUY", "SELL"]
    )
    allowed_sessions: list[TradeSessionTM] = Field(
        default_factory=lambda: ["LONDON", "OVERLAP", "NEW_YORK"]
    )

    breakout_lookbacks: list[int] = Field(default=[10, 15, 20])
    exit_modes: list[ExitModeTM] = Field(
        default=["FIXED_RR", "HYBRID", "ATR_TRAIL"]
    )
    minimum_trades: int = Field(default=100, ge=20, le=2000)
    max_combinations: int = Field(default=20, ge=1, le=50)

    minimum_confidence: float = Field(default=70.0, ge=50.0, le=95.0)
    breakout_buffer_atr: float = Field(default=0.03, ge=0.0, le=0.50)
    adx_minimum: float = Field(default=20.0, ge=10.0, le=50.0)
    minimum_body_atr: float = Field(default=0.22, ge=0.05, le=2.0)
    minimum_efficiency_ratio: float = Field(default=0.20, ge=0.05, le=0.90)
    maximum_spread_atr_ratio: float = Field(default=0.15, ge=0.01, le=1.0)

    spread_points: float | None = Field(default=10.0, ge=0.0, le=100000.0)
    slippage_points: float = Field(default=2.0, ge=0.0, le=500.0)
    commission_r: float = Field(default=0.02, ge=0.0, le=1.0)
    swap_r_per_candle: float = Field(default=0.0, ge=0.0, le=0.20)

    session_filter: SessionFilterTM = "LONDON_NEW_YORK"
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
            raise ValueError("Research harness supports M5, M15, and M30.")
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

    @field_validator("breakout_lookbacks")
    @classmethod
    def normalize_lookbacks(cls, values: list[int]) -> list[int]:
        normalized = sorted({int(value) for value in values})
        if not normalized or any(value < 10 or value > 100 for value in normalized):
            raise ValueError("breakout_lookbacks must be between 10 and 100.")
        return normalized

    @field_validator("exit_modes")
    @classmethod
    def normalize_exit_modes(cls, values: list[ExitModeTM]) -> list[ExitModeTM]:
        normalized = list(dict.fromkeys(values))
        if not normalized:
            raise ValueError("exit_modes cannot be empty.")
        return normalized

    @field_validator("snapshot_id")
    @classmethod
    def validate_snapshot_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            return None
        allowed = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_.")
        if any(character not in allowed for character in normalized):
            raise ValueError("snapshot_id contains unsupported characters.")
        return normalized

    @model_validator(mode="after")
    def validate_request(self) -> "TrendMomentumResearchRequest":
        if self.warmup_candles >= self.candle_count and self.snapshot_id is None:
            raise ValueError("warmup_candles must be lower than candle_count.")
        if self.maximum_stop_atr <= self.stop_atr_multiplier:
            raise ValueError("maximum_stop_atr must be greater than stop_atr_multiplier.")
        combinations = len(self.breakout_lookbacks) * len(self.exit_modes)
        if combinations > self.max_combinations:
            raise ValueError(
                f"Research grid has {combinations} combinations, above "
                f"max_combinations={self.max_combinations}."
            )
        return self


class TrendMomentumResearchCandidate(BaseModel):
    rank: int
    candidate_id: str
    breakout_lookback: int
    exit_mode: ExitModeTM
    score: float
    minimum_trades_passed: bool
    eligible_for_walk_forward: bool
    metrics: TrendMomentumMetrics
    by_direction: list[TrendMomentumDiagnosticRow]
    by_exit_reason: list[TrendMomentumDiagnosticRow]
    by_session: list[TrendMomentumDiagnosticRow]
    result_file: str


class TrendMomentumResearchResponse(BaseModel):
    run_id: str
    symbol: str
    timeframe: str
    engine_version: str
    snapshot_id: str
    snapshot_sha256: str
    snapshot_file: str
    snapshot_created: bool
    requested_candles: int
    candles_loaded: int
    first_candle_at: datetime
    last_candle_at: datetime
    combinations_tested: int
    minimum_trades: int
    allowed_directions: list[DirectionFilterTM]
    allowed_sessions: list[TradeSessionTM]
    candidates: list[TrendMomentumResearchCandidate]
    best_candidate: TrendMomentumResearchCandidate | None
    eligible_candidates: int
    approved_for_demo: bool
    mode: Literal["RESEARCH_ONLY"]
    generated_at: datetime
    warnings: list[str]
