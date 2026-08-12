from __future__ import annotations

from datetime import datetime
from uuid import UUID
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

DecisionType = Literal["BUY", "SELL", "HOLD"]
AnalysisMode = Literal["ANALYSIS_ONLY"]
SessionFilter = Literal[
    "ALL",
    "AUTO",
    "ASIA",
    "LONDON",
    "NEW_YORK",
    "LONDON_NEW_YORK",
]


class Candle(BaseModel):
    timestamp: datetime
    open: float = Field(gt=0.0)
    high: float = Field(gt=0.0)
    low: float = Field(gt=0.0)
    close: float = Field(gt=0.0)
    volume: float = Field(default=0.0, ge=0.0)

    @model_validator(mode="after")
    def validate_ohlc(self) -> "Candle":
        if self.high < max(self.open, self.close):
            raise ValueError("High must be greater than or equal to open and close.")
        if self.low > min(self.open, self.close):
            raise ValueError("Low must be less than or equal to open and close.")
        if self.high < self.low:
            raise ValueError("High cannot be below low.")
        return self


class AIAnalysisRequest(BaseModel):
    symbol: str = Field(min_length=3, max_length=30, examples=["XAUUSD"])
    timeframe: str = Field(default="M15", min_length=2, max_length=5)
    candles: list[Candle] = Field(min_length=60, max_length=5000)
    minimum_confidence: float = Field(default=70.0, ge=50.0, le=95.0)
    risk_per_trade: float = Field(default=1.0, gt=0.0, le=5.0)

    # Optional real higher-timeframe candles. Historical backtests can leave
    # this empty; V2 derives an approximation from the primary candles.
    context_candles: dict[str, list[Candle]] = Field(default_factory=dict)
    point_size: float | None = Field(default=None, gt=0.0)
    spread_points: float | None = Field(default=None, ge=0.0, le=100000.0)
    maximum_spread_points: float | None = Field(default=None, ge=0.0, le=100000.0)
    session_filter: SessionFilter = "ALL"
    enable_regime_filter: bool = True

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

    @field_validator("context_candles")
    @classmethod
    def normalize_context(cls, value: dict[str, list[Candle]]) -> dict[str, list[Candle]]:
        allowed = {"M1", "M5", "M15", "M30", "H1", "H4", "D1"}
        normalized: dict[str, list[Candle]] = {}
        for timeframe, candles in value.items():
            key = timeframe.strip().upper()
            if key not in allowed:
                raise ValueError(f"Unsupported context timeframe: {timeframe}")
            normalized[key] = candles
        return normalized


class AIAnalysisResponse(BaseModel):
    symbol: str
    timeframe: str
    decision: DecisionType
    confidence: float
    minimum_confidence: float
    threshold_passed: bool
    allowed_to_trade: bool
    mode: AnalysisMode
    engine_version: str
    generated_at: datetime
    indicators: dict[str, float]
    strategy_scores: dict[str, float]
    reasons: list[str]
    warnings: list[str]

    data_source: str = "DEMO_CANDLES"
    candle_count: int | None = None
    latest_candle_at: datetime | None = None
    mt5_server: str | None = None
    mt5_account_id: UUID | None = None

    market_regime: str = "UNKNOWN"
    instrument_type: str = "OTHER"
    higher_timeframe_alignment: float = 0.0
    context_timeframes_used: list[str] = Field(default_factory=list)
    session_filter_passed: bool = True
    spread_filter_passed: bool | None = None
    learning_ready: bool = True
    learning_snapshot: dict[str, Any] = Field(default_factory=dict)
