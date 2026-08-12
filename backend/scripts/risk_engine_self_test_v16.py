from __future__ import annotations

from decimal import Decimal
import json

from app.risk.engine_v16 import (
    RiskEngineV16,
    RiskEvaluationInputV16,
)


def run_case(name: str, **overrides) -> dict:
    values = {
        "equity": Decimal("10000"),
        "entry_price": Decimal("1.10000"),
        "stop_loss_price": Decimal("1.09500"),
        "tick_size": Decimal("0.00001"),
        "tick_value": Decimal("1.00"),
        "volume_min": Decimal("0.01"),
        "volume_max": Decimal("100.00"),
        "volume_step": Decimal("0.01"),
        "confidence": Decimal("76"),
        "direction": "BUY",
        "session": "LONDON",
        "spread_points": Decimal("10"),
        "open_positions": 0,
        "daily_loss_percent": Decimal("0"),
        "drawdown_percent": Decimal("0"),
    }
    values.update(overrides)

    engine = RiskEngineV16()
    result = engine.evaluate(RiskEvaluationInputV16(**values))
    payload = result.to_dict()
    payload["case"] = name
    return payload


def main() -> int:
    engine = RiskEngineV16()

    approved = run_case("APPROVED_BASELINE")
    low_confidence = run_case(
        "BLOCK_LOW_CONFIDENCE",
        confidence=Decimal("60"),
    )
    daily_limit = run_case(
        "BLOCK_DAILY_LOSS",
        daily_loss_percent=Decimal("2.00"),
    )
    spread_limit = run_case(
        "BLOCK_SPREAD",
        spread_points=Decimal("30"),
    )

    assert approved["approved"] is True
    assert approved["approved_volume"] > 0
    assert low_confidence["approved"] is False
    assert "CONFIDENCE_BELOW_THRESHOLD" in (
        low_confidence["rejection_codes"]
    )
    assert daily_limit["approved"] is False
    assert "DAILY_LOSS_LIMIT_REACHED" in (
        daily_limit["rejection_codes"]
    )
    assert spread_limit["approved"] is False
    assert "SPREAD_TOO_HIGH" in spread_limit["rejection_codes"]

    output = {
        "engine": engine.describe(),
        "tests": [
            approved,
            low_confidence,
            daily_limit,
            spread_limit,
        ],
        "safety": {
            "broker_order_execution": False,
            "demo_approved": False,
            "live_approved": False,
        },
    }

    print(json.dumps(output, indent=2))
    print("\nRisk Engine V1.6 self-test: PASSED")
    print("Broker order execution remains disabled.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
