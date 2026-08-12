from __future__ import annotations

from dataclasses import asdict, dataclass
from decimal import Decimal, ROUND_DOWN
from typing import Iterable


@dataclass(frozen=True)
class RiskPolicyV16:
    risk_per_trade_percent: Decimal = Decimal("0.50")
    maximum_daily_loss_percent: Decimal = Decimal("2.00")
    maximum_drawdown_percent: Decimal = Decimal("5.00")
    minimum_confidence: Decimal = Decimal("70.00")
    maximum_open_positions: int = 1
    maximum_spread_points: Decimal = Decimal("25.0")
    allowed_directions: tuple[str, ...] = ("BUY",)
    allowed_sessions: tuple[str, ...] = ("LONDON", "OVERLAP")


@dataclass(frozen=True)
class RiskEvaluationInputV16:
    equity: Decimal
    entry_price: Decimal
    stop_loss_price: Decimal
    tick_size: Decimal
    tick_value: Decimal
    volume_min: Decimal
    volume_max: Decimal
    volume_step: Decimal
    confidence: Decimal
    direction: str
    session: str
    spread_points: Decimal
    open_positions: int = 0
    daily_loss_percent: Decimal = Decimal("0")
    drawdown_percent: Decimal = Decimal("0")


@dataclass(frozen=True)
class RiskEvaluationResultV16:
    approved: bool
    risk_amount: Decimal
    stop_distance: Decimal
    stop_ticks: Decimal
    risk_per_lot: Decimal
    raw_volume: Decimal
    approved_volume: Decimal
    estimated_risk_amount: Decimal
    estimated_risk_percent: Decimal
    rejection_codes: tuple[str, ...]
    warnings: tuple[str, ...]

    def to_dict(self) -> dict:
        payload = asdict(self)
        for key, value in list(payload.items()):
            if isinstance(value, Decimal):
                payload[key] = float(value)
            elif isinstance(value, tuple):
                payload[key] = list(value)
        return payload


class RiskEngineV16:
    VERSION = "FOREXAI_RISK_ENGINE_V1.6"
    MODE = "CALCULATION_ONLY"
    ORDER_EXECUTION_ENABLED = False

    def __init__(self, policy: RiskPolicyV16 | None = None) -> None:
        self.policy = policy or RiskPolicyV16()

    @staticmethod
    def _floor_to_step(
        value: Decimal,
        step: Decimal,
    ) -> Decimal:
        if step <= 0:
            raise ValueError("volume_step must be greater than zero.")

        units = (value / step).to_integral_value(
            rounding=ROUND_DOWN
        )
        return units * step

    @staticmethod
    def _require_positive(
        name: str,
        value: Decimal,
    ) -> None:
        if value <= 0:
            raise ValueError(f"{name} must be greater than zero.")

    def evaluate(
        self,
        data: RiskEvaluationInputV16,
    ) -> RiskEvaluationResultV16:
        self._require_positive("equity", data.equity)
        self._require_positive("entry_price", data.entry_price)
        self._require_positive("stop_loss_price", data.stop_loss_price)
        self._require_positive("tick_size", data.tick_size)
        self._require_positive("tick_value", data.tick_value)
        self._require_positive("volume_min", data.volume_min)
        self._require_positive("volume_max", data.volume_max)
        self._require_positive("volume_step", data.volume_step)

        direction = data.direction.upper().strip()
        session = data.session.upper().strip()

        rejection_codes: list[str] = []
        warnings: list[str] = []

        if direction not in self.policy.allowed_directions:
            rejection_codes.append("DIRECTION_BLOCKED")

        if session not in self.policy.allowed_sessions:
            rejection_codes.append("SESSION_BLOCKED")

        if data.confidence < self.policy.minimum_confidence:
            rejection_codes.append("CONFIDENCE_BELOW_THRESHOLD")

        if data.open_positions >= self.policy.maximum_open_positions:
            rejection_codes.append("MAXIMUM_OPEN_POSITIONS_REACHED")

        if data.daily_loss_percent >= self.policy.maximum_daily_loss_percent:
            rejection_codes.append("DAILY_LOSS_LIMIT_REACHED")

        if data.drawdown_percent >= self.policy.maximum_drawdown_percent:
            rejection_codes.append("DRAWDOWN_LIMIT_REACHED")

        if data.spread_points > self.policy.maximum_spread_points:
            rejection_codes.append("SPREAD_TOO_HIGH")

        if direction == "BUY" and data.stop_loss_price >= data.entry_price:
            rejection_codes.append("INVALID_BUY_STOP_LOSS")

        if direction == "SELL" and data.stop_loss_price <= data.entry_price:
            rejection_codes.append("INVALID_SELL_STOP_LOSS")

        stop_distance = abs(data.entry_price - data.stop_loss_price)
        stop_ticks = stop_distance / data.tick_size
        risk_per_lot = stop_ticks * data.tick_value

        risk_amount = (
            data.equity
            * self.policy.risk_per_trade_percent
            / Decimal("100")
        )

        raw_volume = (
            risk_amount / risk_per_lot
            if risk_per_lot > 0
            else Decimal("0")
        )

        stepped_volume = self._floor_to_step(
            raw_volume,
            data.volume_step,
        )
        approved_volume = min(stepped_volume, data.volume_max)

        if approved_volume < data.volume_min:
            approved_volume = Decimal("0")
            rejection_codes.append("VOLUME_BELOW_BROKER_MINIMUM")

        estimated_risk_amount = approved_volume * risk_per_lot
        estimated_risk_percent = (
            estimated_risk_amount / data.equity * Decimal("100")
        )

        if approved_volume == data.volume_max and raw_volume > data.volume_max:
            warnings.append("VOLUME_CAPPED_AT_BROKER_MAXIMUM")

        if estimated_risk_percent > self.policy.risk_per_trade_percent:
            rejection_codes.append("ESTIMATED_RISK_EXCEEDS_POLICY")

        approved = len(rejection_codes) == 0

        if not approved:
            approved_volume = Decimal("0")
            estimated_risk_amount = Decimal("0")
            estimated_risk_percent = Decimal("0")

        return RiskEvaluationResultV16(
            approved=approved,
            risk_amount=risk_amount,
            stop_distance=stop_distance,
            stop_ticks=stop_ticks,
            risk_per_lot=risk_per_lot,
            raw_volume=raw_volume,
            approved_volume=approved_volume,
            estimated_risk_amount=estimated_risk_amount,
            estimated_risk_percent=estimated_risk_percent,
            rejection_codes=tuple(dict.fromkeys(rejection_codes)),
            warnings=tuple(warnings),
        )

    def describe(self) -> dict:
        return {
            "version": self.VERSION,
            "mode": self.MODE,
            "order_execution_enabled": self.ORDER_EXECUTION_ENABLED,
            "policy": {
                "risk_per_trade_percent": float(
                    self.policy.risk_per_trade_percent
                ),
                "maximum_daily_loss_percent": float(
                    self.policy.maximum_daily_loss_percent
                ),
                "maximum_drawdown_percent": float(
                    self.policy.maximum_drawdown_percent
                ),
                "minimum_confidence": float(
                    self.policy.minimum_confidence
                ),
                "maximum_open_positions": (
                    self.policy.maximum_open_positions
                ),
                "maximum_spread_points": float(
                    self.policy.maximum_spread_points
                ),
                "allowed_directions": list(
                    self.policy.allowed_directions
                ),
                "allowed_sessions": list(
                    self.policy.allowed_sessions
                ),
            },
        }
