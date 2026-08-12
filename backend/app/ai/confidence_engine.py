from app.ai.strategy_engine import StrategyScores


def calculate_confidence(*, decision: str, scores: StrategyScores) -> float:
    signal_strength = abs(scores.combined)

    if decision == "HOLD":
        hold_confidence = 100.0 - min(signal_strength / 0.22, 1.0) * 40.0
        return round(hold_confidence, 2)

    direction = 1.0 if decision == "BUY" else -1.0
    component_scores = [scores.trend, scores.momentum, scores.breakout]
    agreement_count = sum(
        1 for score in component_scores if score * direction > 0.0
    )
    agreement = agreement_count / len(component_scores)

    confidence = (
        50.0
        + min(signal_strength, 1.0) * 35.0
        + agreement * 15.0
    )

    return round(max(0.0, min(100.0, confidence)), 2)
