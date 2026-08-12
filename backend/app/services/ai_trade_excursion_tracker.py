from __future__ import annotations

from dataclasses import dataclass
from typing import Any


def _normalize_direction(
    value: str,
) -> str:

    side = (
        str(value)
        .strip()
        .lower()
    )

    if side in {
        "buy",
        "long",
    }:
        return "long"

    if side in {
        "sell",
        "short",
    }:
        return "short"

    raise ValueError(
        "Direction must be long/buy or short/sell."
    )


@dataclass(
    frozen=True,
    slots=True,
)
class TradeExcursionSnapshot:

    direction: str

    entry_price: float
    stop_loss: float
    take_profit: float

    best_price: float
    worst_price: float

    observation_count: int

    favorable_distance: float
    adverse_distance: float

    mfe_r: float
    mae_r: float

    max_target_progress_percent: float
    max_adverse_percent_of_risk: float


    def to_dict(
        self,
    ) -> dict[str, Any]:

        return {
            "direction": self.direction,

            "entry_price": self.entry_price,
            "stop_loss": self.stop_loss,
            "take_profit": self.take_profit,

            "best_price": self.best_price,
            "worst_price": self.worst_price,

            "observation_count": (
                self.observation_count
            ),

            "favorable_distance": (
                self.favorable_distance
            ),

            "adverse_distance": (
                self.adverse_distance
            ),

            "mfe_r": self.mfe_r,
            "mae_r": self.mae_r,

            "max_target_progress_percent": (
                self.max_target_progress_percent
            ),

            "max_adverse_percent_of_risk": (
                self.max_adverse_percent_of_risk
            ),
        }


class TradeExcursionTracker:

    def __init__(
        self,
        *,
        direction: str,
        entry_price: float,
        stop_loss: float,
        take_profit: float,

        best_price: float | None = None,
        worst_price: float | None = None,

        observation_count: int = 0,
    ) -> None:

        self.direction = (
            _normalize_direction(
                direction
            )
        )

        self.entry_price = float(
            entry_price
        )

        self.stop_loss = float(
            stop_loss
        )

        self.take_profit = float(
            take_profit
        )


        if self.direction == "long":

            valid = (
                self.stop_loss
                < self.entry_price
                < self.take_profit
            )

        else:

            valid = (
                self.take_profit
                < self.entry_price
                < self.stop_loss
            )


        if not valid:
            raise ValueError(
                "Invalid trade geometry."
            )


        self.risk_distance = abs(
            self.entry_price
            - self.stop_loss
        )

        self.target_distance = abs(
            self.take_profit
            - self.entry_price
        )


        if (
            self.risk_distance <= 0.0
            or self.target_distance <= 0.0
        ):
            raise ValueError(
                "Risk and target distances must be positive."
            )


        self.best_price = (
            float(best_price)
            if best_price is not None
            else self.entry_price
        )

        self.worst_price = (
            float(worst_price)
            if worst_price is not None
            else self.entry_price
        )

        self.observation_count = max(
            0,
            int(
                observation_count
            ),
        )


    def update(
        self,
        observed_price: float,
    ) -> TradeExcursionSnapshot:

        price = float(
            observed_price
        )


        if price <= 0.0:
            raise ValueError(
                "Observed price must be positive."
            )


        if self.direction == "long":

            self.best_price = max(
                self.best_price,
                price,
            )

            self.worst_price = min(
                self.worst_price,
                price,
            )

        else:

            self.best_price = min(
                self.best_price,
                price,
            )

            self.worst_price = max(
                self.worst_price,
                price,
            )


        self.observation_count += 1


        return self.snapshot()


    def snapshot(
        self,
    ) -> TradeExcursionSnapshot:

        if self.direction == "long":

            favorable_distance = max(
                0.0,
                self.best_price
                - self.entry_price,
            )

            adverse_distance = max(
                0.0,
                self.entry_price
                - self.worst_price,
            )

        else:

            favorable_distance = max(
                0.0,
                self.entry_price
                - self.best_price,
            )

            adverse_distance = max(
                0.0,
                self.worst_price
                - self.entry_price,
            )


        mfe_r = (
            favorable_distance
            / self.risk_distance
        )

        mae_r = (
            adverse_distance
            / self.risk_distance
        )


        target_progress = (
            favorable_distance
            / self.target_distance
            * 100.0
        )


        adverse_percent = (
            mae_r
            * 100.0
        )


        return TradeExcursionSnapshot(
            direction=self.direction,

            entry_price=self.entry_price,
            stop_loss=self.stop_loss,
            take_profit=self.take_profit,

            best_price=self.best_price,
            worst_price=self.worst_price,

            observation_count=(
                self.observation_count
            ),

            favorable_distance=(
                favorable_distance
            ),

            adverse_distance=(
                adverse_distance
            ),

            mfe_r=mfe_r,
            mae_r=mae_r,

            max_target_progress_percent=(
                target_progress
            ),

            max_adverse_percent_of_risk=(
                adverse_percent
            ),
        )


    def to_state_dict(
        self,
    ) -> dict[str, Any]:

        return {
            "direction": self.direction,

            "entry_price": self.entry_price,
            "stop_loss": self.stop_loss,
            "take_profit": self.take_profit,

            "best_price": self.best_price,
            "worst_price": self.worst_price,

            "observation_count": (
                self.observation_count
            ),
        }


    @classmethod
    def from_state_dict(
        cls,
        state: dict[str, Any],
    ) -> "TradeExcursionTracker":

        if not isinstance(
            state,
            dict,
        ):
            raise ValueError(
                "Excursion state must be a dictionary."
            )


        return cls(
            direction=state[
                "direction"
            ],

            entry_price=state[
                "entry_price"
            ],

            stop_loss=state[
                "stop_loss"
            ],

            take_profit=state[
                "take_profit"
            ],

            best_price=state.get(
                "best_price"
            ),

            worst_price=state.get(
                "worst_price"
            ),

            observation_count=state.get(
                "observation_count",
                0,
            ),
        )
