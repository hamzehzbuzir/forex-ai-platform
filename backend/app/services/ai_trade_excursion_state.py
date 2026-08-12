from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.services.ai_trade_excursion_tracker import (
    TradeExcursionTracker,
)


STATE_PATH = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "learning"
    / "trade_excursion_state.json"
)


_LOCK = threading.Lock()


def _utc_iso() -> str:

    return datetime.now(
        timezone.utc
    ).isoformat()


def _resolve_path(
    state_path: Path | str | None,
) -> Path:

    if state_path is None:
        return STATE_PATH

    return Path(
        state_path
    )


def _load_all(
    path: Path,
) -> dict[str, Any]:

    if not path.exists():
        return {}

    try:

        raw = path.read_text(
            encoding="utf-8"
        )

        data = json.loads(
            raw
        )

        if isinstance(
            data,
            dict,
        ):
            return data

    except Exception:
        pass

    return {}


def _save_all(
    path: Path,
    data: dict[str, Any],
) -> None:

    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    temporary = path.with_suffix(
        path.suffix + ".tmp"
    )

    temporary.write_text(
        json.dumps(
            data,
            indent=2,
            sort_keys=True,
        ),
        encoding="utf-8",
    )

    temporary.replace(
        path
    )


def load_trade_excursion_state(
    *,
    decision_id: Any,
    position_ticket: int | None = None,
    state_path: Path | str | None = None,
) -> TradeExcursionTracker | None:

    path = _resolve_path(
        state_path
    )

    key = str(
        decision_id
    )


    with _LOCK:

        data = _load_all(
            path
        )

        row = data.get(
            key
        )


        if not isinstance(
            row,
            dict,
        ):
            return None


        saved_ticket = row.get(
            "position_ticket"
        )


        if (
            position_ticket is not None
            and saved_ticket is not None
            and int(saved_ticket)
            != int(position_ticket)
        ):
            return None


        tracker_state = row.get(
            "tracker"
        )


        if not isinstance(
            tracker_state,
            dict,
        ):
            return None


        try:

            return (
                TradeExcursionTracker
                .from_state_dict(
                    tracker_state
                )
            )

        except Exception:

            return None


def save_trade_excursion_state(
    *,
    decision_id: Any,
    position_ticket: int,
    tracker: TradeExcursionTracker,
    state_path: Path | str | None = None,
) -> None:

    path = _resolve_path(
        state_path
    )

    key = str(
        decision_id
    )


    with _LOCK:

        data = _load_all(
            path
        )

        data[
            key
        ] = {
            "position_ticket": int(
                position_ticket
            ),

            "tracker": (
                tracker.to_state_dict()
            ),

            "updated_at": (
                _utc_iso()
            ),
        }


        _save_all(
            path,
            data,
        )


def clear_trade_excursion_state(
    *,
    decision_id: Any,
    state_path: Path | str | None = None,
) -> None:

    path = _resolve_path(
        state_path
    )

    key = str(
        decision_id
    )


    with _LOCK:

        data = _load_all(
            path
        )


        if key not in data:
            return


        del data[
            key
        ]


        if data:

            _save_all(
                path,
                data,
            )

        else:

            try:
                path.unlink(
                    missing_ok=True
                )
            except Exception:
                pass
