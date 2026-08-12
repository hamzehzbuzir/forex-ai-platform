from __future__ import annotations

from dataclasses import dataclass
from typing import Any


FULL_OBSERVED_EXCURSION_MODE = (
    "OBSERVED_POLLING_PLUS_EXIT_V1"
)

PARTIAL_RECOVERED_TRADE = (
    "PARTIAL_RECOVERED_TRADE"
)


@dataclass(
    frozen=True,
    slots=True,
)
class ExcursionRecoveryPolicy:
    mode: str
    publish_observed_excursion: bool


def classify_excursion_recovery(
    *,
    recovered_trade: bool,
    tracker_restored: bool,
) -> ExcursionRecoveryPolicy:

    if (
        recovered_trade
        and not tracker_restored
    ):
        return ExcursionRecoveryPolicy(
            mode=PARTIAL_RECOVERED_TRADE,
            publish_observed_excursion=False,
        )

    return ExcursionRecoveryPolicy(
        mode=FULL_OBSERVED_EXCURSION_MODE,
        publish_observed_excursion=True,
    )


def apply_excursion_recovery_policy(
    *,
    result_data: dict[str, Any],
    policy: ExcursionRecoveryPolicy,
) -> dict[str, Any]:

    if not isinstance(result_data, dict):
        raise TypeError(
            "result_data must be a dictionary."
        )

    safe_result = dict(result_data)

    safe_result[
        "mae_mfe_observation_mode"
    ] = policy.mode

    if policy.publish_observed_excursion:
        return safe_result

    # A recovered trade without a previously saved
    # tracker was not observed for its full lifetime.
    #
    # Never publish the partial excursion as if it
    # were complete full-life MAE/MFE.
    blocked_fields = (
        "mae",
        "mfe",
        "best_price",
        "worst_price",
        "favorable_distance",
        "adverse_distance",
        "max_target_progress_percent",
        "max_adverse_percent_of_risk",
    )

    for field_name in blocked_fields:
        safe_result[field_name] = None

    return safe_result
