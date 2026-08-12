"""Central safety-oriented defaults for AI decisioning."""
from dataclasses import dataclass


@dataclass(frozen=True)
class EngineConfig:
    # Confidence is a model score, NOT a guaranteed win probability.
    min_confidence_to_trade: float = 0.70
    allow_rule_based_cold_start: bool = False
    model_version_fallback: str = "rule_based_v0"
