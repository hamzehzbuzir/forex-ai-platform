from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(
    frozen=True,
    slots=True,
)
class PostTradeDiagnosis:

    result: str
    primary_cause: str
    title: str

    observations: tuple[str, ...]
    cautions: tuple[str, ...]

    direction_quality: str
    entry_quality: str | None
    sl_quality: str
    target_quality: str
    trade_management_quality: str

    exit_reason: str | None

    mae_r: float | None
    mfe_r: float | None

    max_adverse_percent_of_risk: float | None
    max_target_progress_percent: float | None

    diagnostic_confidence: str

    ai_lesson: str


    def to_dict(
        self,
    ) -> dict[str, Any]:

        return {
            "result": self.result,
            "primary_cause": self.primary_cause,
            "title": self.title,

            "observations": list(
                self.observations
            ),

            "cautions": list(
                self.cautions
            ),

            "direction_quality": (
                self.direction_quality
            ),

            "entry_quality": (
                self.entry_quality
            ),

            "sl_quality": (
                self.sl_quality
            ),

            "target_quality": (
                self.target_quality
            ),

            "trade_management_quality": (
                self.trade_management_quality
            ),

            "exit_reason": (
                self.exit_reason
            ),

            "mae_r": self.mae_r,
            "mfe_r": self.mfe_r,

            "max_adverse_percent_of_risk": (
                self.max_adverse_percent_of_risk
            ),

            "max_target_progress_percent": (
                self.max_target_progress_percent
            ),

            "diagnostic_confidence": (
                self.diagnostic_confidence
            ),

            "ai_lesson": (
                self.ai_lesson
            ),
        }


def _direction(
    value: str,
) -> str:

    normalized = (
        str(value)
        .strip()
        .lower()
    )

    if normalized in {
        "buy",
        "long",
    }:
        return "long"

    if normalized in {
        "sell",
        "short",
    }:
        return "short"

    raise ValueError(
        "Direction must be long/buy or short/sell."
    )


def _result(
    value: str,
) -> str:

    normalized = (
        str(value)
        .strip()
        .upper()
    )

    if normalized in {
        "WIN",
        "LOSS",
        "BREAKEVEN",
        "BREAK_EVEN",
        "BE",
    }:
        if normalized in {
            "BREAK_EVEN",
            "BE",
        }:
            return "BREAKEVEN"

        return normalized

    return "UNKNOWN"


def _near(
    value: float,
    target: float,
    tolerance: float,
) -> bool:

    return (
        abs(
            value
            - target
        )
        <= tolerance
    )


def diagnose_closed_trade(
    *,
    strategy: str,
    direction: str,

    result: str,

    entry: float,
    stop_loss: float,
    take_profit: float,
    exit_price: float,

    exit_reason: str | None = None,

    # Best and worst executable prices observed
    # while the position was open.
    #
    # LONG:
    # best_price  = highest observed executable price
    # worst_price = lowest observed executable price
    #
    # SHORT:
    # best_price  = lowest observed executable price
    # worst_price = highest observed executable price
    best_price: float | None = None,
    worst_price: float | None = None,

    # Precision Entry Engine grade saved before entry.
    entry_quality: str | None = None,
) -> PostTradeDiagnosis:

    side = _direction(
        direction
    )

    result_value = _result(
        result
    )

    entry = float(entry)
    stop_loss = float(stop_loss)
    take_profit = float(take_profit)
    exit_price = float(exit_price)

    reason = (
        str(exit_reason)
        .strip()
        .upper()
        if exit_reason
        else None
    )


    if side == "long":

        valid_geometry = (
            stop_loss
            < entry
            < take_profit
        )

    else:

        valid_geometry = (
            take_profit
            < entry
            < stop_loss
        )


    if not valid_geometry:
        raise ValueError(
            "Invalid trade geometry."
        )


    risk_distance = abs(
        entry
        - stop_loss
    )

    target_distance = abs(
        take_profit
        - entry
    )


    if (
        risk_distance <= 0.0
        or target_distance <= 0.0
    ):
        raise ValueError(
            "Risk and target distances must be positive."
        )


    adverse_distance = None
    favorable_distance = None


    if worst_price is not None:

        worst = float(
            worst_price
        )

        if side == "long":
            adverse_distance = max(
                0.0,
                entry - worst,
            )

        else:
            adverse_distance = max(
                0.0,
                worst - entry,
            )


    if best_price is not None:

        best = float(
            best_price
        )

        if side == "long":
            favorable_distance = max(
                0.0,
                best - entry,
            )

        else:
            favorable_distance = max(
                0.0,
                entry - best,
            )


    mae_r = (
        adverse_distance
        / risk_distance
        if adverse_distance is not None
        else None
    )

    mfe_r = (
        favorable_distance
        / risk_distance
        if favorable_distance is not None
        else None
    )

    max_adverse_percent = (
        mae_r * 100.0
        if mae_r is not None
        else None
    )

    max_target_progress = (
        favorable_distance
        / target_distance
        * 100.0
        if favorable_distance is not None
        else None
    )


    # Small price tolerance only for identifying
    # an exit that is effectively at SL / TP.
    #
    # It is NOT used to alter SL or TP.
    exit_tolerance = (
        risk_distance
        * 0.05
    )


    tp_reached = (
        reason == "TAKE_PROFIT"
        or (
            reason is not None
            and "TAKE_PROFIT" in reason
        )
        or _near(
            exit_price,
            take_profit,
            exit_tolerance,
        )
    )


    sl_reached = (
        reason == "STOP_LOSS"
        or (
            reason is not None
            and "STOP_LOSS" in reason
        )
        or _near(
            exit_price,
            stop_loss,
            exit_tolerance,
        )
    )


    profit_protection = bool(
        reason
        and (
            "PROFIT_PROTECTION"
            in reason
        )
    )


    break_even_exit = bool(
        reason
        and (
            "BREAK_EVEN"
            in reason
            or reason == "BREAKEVEN"
        )
    )


    observations: list[str] = []
    cautions: list[str] = []


    # ==================================================
    # PRIMARY RESULT / CAUSE
    # ==================================================

    if tp_reached:

        primary_cause = (
            "TAKE_PROFIT_REACHED"
        )

        title = (
            "Trade reached its planned market target"
        )

        observations.extend(
            (
                "The planned take-profit area was reached.",
                "Price moved far enough in the expected direction to complete the target.",
            )
        )


    elif profit_protection:

        primary_cause = (
            "PROFIT_PROTECTION_EXIT"
        )

        title = (
            "Profit protection closed the trade"
        )

        observations.extend(
            (
                "The position reached a protected profit stage.",
                "The trade was closed after a qualifying retracement from peak progress.",
            )
        )


    elif break_even_exit or result_value == "BREAKEVEN":

        primary_cause = (
            "BREAK_EVEN_EXIT"
        )

        title = (
            "Trade closed around break-even"
        )

        observations.append(
            "The trade was protected near the original entry price."
        )


    elif sl_reached:

        primary_cause = (
            "STRUCTURAL_INVALIDATION_REACHED"
        )

        title = (
            "Trade reached its stop-loss / invalidation area"
        )

        observations.extend(
            (
                "Price moved against the position to the planned stop area.",
                "The planned target was not reached before invalidation.",
            )
        )


    elif result_value == "WIN":

        primary_cause = (
            "PROFITABLE_EXIT"
        )

        title = (
            "Trade closed with a profit"
        )

        observations.append(
            "The realized trade result was profitable."
        )

        cautions.append(
            "The exact winning mechanism cannot be proven without a specific exit reason."
        )


    elif result_value == "LOSS":

        primary_cause = (
            "LOSING_EXIT"
        )

        title = (
            "Trade closed with a loss"
        )

        observations.append(
            "The realized trade result was negative."
        )

        cautions.append(
            "The exact loss mechanism cannot be proven without a specific exit reason."
        )


    else:

        primary_cause = (
            "UNKNOWN_EXIT"
        )

        title = (
            "Trade outcome requires more data"
        )

        cautions.append(
            "The available result data is insufficient for a reliable post-trade diagnosis."
        )


    # ==================================================
    # DIRECTION QUALITY
    # ==================================================

    if tp_reached:

        direction_quality = (
            "CORRECT_TO_TARGET"
        )


    elif (
        max_target_progress is not None
        and max_target_progress >= 70.0
    ):

        direction_quality = (
            "INITIALLY_CORRECT_THEN_REVERSED"
        )

        observations.append(
            "Price made substantial progress toward the target before the later reversal."
        )


    elif sl_reached:

        if (
            max_target_progress is not None
            and max_target_progress < 30.0
        ):
            direction_quality = (
                "FAILED_EARLY"
            )

            observations.append(
                "The trade made limited favorable progress before invalidation."
            )

        else:
            direction_quality = (
                "DID_NOT_COMPLETE_TARGET"
            )


    elif result_value == "WIN":

        direction_quality = (
            "FAVORABLE"
        )


    elif result_value == "LOSS":

        direction_quality = (
            "UNFAVORABLE_REALIZED_RESULT"
        )


    else:

        direction_quality = (
            "UNDETERMINED"
        )


    # ==================================================
    # SL QUALITY
    #
    # IMPORTANT:
    # A stop-loss being hit does NOT prove that the stop
    # placement was bad.
    # ==================================================

    if sl_reached:

        sl_quality = (
            "STOP_PERFORMED_AS_DESIGNED"
        )

        cautions.append(
            "A stop-loss hit does not by itself prove that the stop was too tight or incorrectly placed."
        )


    elif (
        mae_r is not None
        and mae_r < 1.0
    ):

        sl_quality = (
            "INVALIDATION_NOT_REACHED"
        )


    else:

        sl_quality = (
            "UNDETERMINED"
        )


    # ==================================================
    # TARGET QUALITY
    # ==================================================

    if tp_reached:

        target_quality = (
            "TARGET_REACHED"
        )


    elif profit_protection:

        target_quality = (
            "TARGET_NOT_REACHED_PROFIT_PROTECTED"
        )


    elif result_value == "LOSS":

        target_quality = (
            "TARGET_NOT_REACHED"
        )


    else:

        target_quality = (
            "UNDETERMINED"
        )


    # ==================================================
    # TRADE MANAGEMENT QUALITY
    # ==================================================

    if profit_protection:

        trade_management_quality = (
            "PROFIT_PROTECTION_WORKED"
        )


    elif break_even_exit:

        trade_management_quality = (
            "BREAK_EVEN_PROTECTION"
        )


    elif tp_reached:

        trade_management_quality = (
            "PLANNED_TARGET_EXIT"
        )


    elif sl_reached:

        trade_management_quality = (
            "PLANNED_RISK_EXIT"
        )


    else:

        trade_management_quality = (
            "UNDETERMINED"
        )


    # ==================================================
    # DIAGNOSTIC CONFIDENCE
    # ==================================================

    if (
        reason
        and best_price is not None
        and worst_price is not None
    ):

        diagnostic_confidence = (
            "HIGH"
        )


    elif (
        reason
        or (
            best_price is not None
            and worst_price is not None
        )
    ):

        diagnostic_confidence = (
            "MEDIUM"
        )


    else:

        diagnostic_confidence = (
            "LOW"
        )


    # ==================================================
    # CONSERVATIVE AI LESSON
    #
    # No causal claims that the data cannot prove.
    # ==================================================

    strategy_name = (
        str(strategy)
        .strip()
        or "strategy"
    )


    if tp_reached:

        ai_lesson = (
            f"{strategy_name}: this completed trade reached "
            "its planned target. Preserve the entry, structure, "
            "session and regime features for comparison with "
            "future trades."
        )


    elif (
        sl_reached
        and direction_quality == "FAILED_EARLY"
    ):

        ai_lesson = (
            f"{strategy_name}: this trade invalidated with "
            "limited favorable movement. Compare its entry "
            "confirmation, regime and structure with stronger "
            "examples before changing the strategy."
        )


    elif (
        sl_reached
        and direction_quality
        == "INITIALLY_CORRECT_THEN_REVERSED"
    ):

        ai_lesson = (
            f"{strategy_name}: direction initially worked but "
            "the move later reversed before target completion. "
            "Review entry timing, target distance and trade "
            "management separately; do not automatically blame "
            "the stop-loss."
        )


    elif profit_protection:

        ai_lesson = (
            f"{strategy_name}: the trade made meaningful progress "
            "and profit protection preserved part of the move. "
            "Compare peak progress and retracement behavior with "
            "future trades."
        )


    elif result_value == "LOSS":

        ai_lesson = (
            f"{strategy_name}: record this as a losing example, "
            "but do not assume every component was wrong. "
            "Compare direction, entry, SL, target, regime and "
            "management features independently."
        )


    else:

        ai_lesson = (
            f"{strategy_name}: preserve this outcome and its "
            "market context for future controlled learning."
        )


    return PostTradeDiagnosis(
        result=result_value,

        primary_cause=(
            primary_cause
        ),

        title=title,

        observations=tuple(
            observations
        ),

        cautions=tuple(
            cautions
        ),

        direction_quality=(
            direction_quality
        ),

        entry_quality=(
            entry_quality
        ),

        sl_quality=(
            sl_quality
        ),

        target_quality=(
            target_quality
        ),

        trade_management_quality=(
            trade_management_quality
        ),

        exit_reason=reason,

        mae_r=mae_r,
        mfe_r=mfe_r,

        max_adverse_percent_of_risk=(
            max_adverse_percent
        ),

        max_target_progress_percent=(
            max_target_progress
        ),

        diagnostic_confidence=(
            diagnostic_confidence
        ),

        ai_lesson=(
            ai_lesson
        ),
    )
