from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import gzip
import hashlib
import json
from pathlib import Path

from app.schemas.ai_analysis import Candle
from app.services.mt5_history_service import (
    MT5HistoryBatch,
    MT5HistoryError,
    read_historical_candles,
)


@dataclass(frozen=True, slots=True)
class FrozenHistorySnapshot:
    snapshot_id: str
    sha256: str
    file_path: Path
    history: MT5HistoryBatch
    created: bool
    requested_candles: int
    warnings: list[str]


def _backend_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _snapshot_root() -> Path:
    root = _backend_root() / "research_data" / "trend_momentum_snapshots"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _canonical_payload(
    history: MT5HistoryBatch,
    requested_candles: int,
) -> dict[str, object]:
    return {
        "format_version": 2,
        "requested_candles": requested_candles,
        "symbol": history.symbol,
        "timeframe": history.timeframe,
        "server": history.server,
        "first_candle_at": history.first_candle_at.isoformat(),
        "last_candle_at": history.last_candle_at.isoformat(),
        "point": history.point,
        "digits": history.digits,
        "current_spread_points": history.current_spread_points,
        "timestamp_mode": history.timestamp_mode,
        "server_timezone": history.server_timezone,
        "detected_offset_hours": history.detected_offset_hours,
        "candles": [
            candle.model_dump(mode="json")
            for candle in history.candles
        ],
    }


def _serialize(payload: dict[str, object]) -> bytes:
    return json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def create_snapshot(
    *,
    symbol: str,
    timeframe: str,
    count: int,
    save: bool,
) -> FrozenHistorySnapshot:
    history = read_historical_candles(
        symbol=symbol,
        timeframe=timeframe,
        count=count,
    )
    payload = _canonical_payload(history, count)
    raw = _serialize(payload)
    digest = hashlib.sha256(raw).hexdigest()
    snapshot_id = (
        f"{history.symbol}-{history.timeframe}-{len(history.candles)}-"
        f"{history.first_candle_at:%Y%m%d}-"
        f"{history.last_candle_at:%Y%m%d}-"
        f"{digest[:12]}"
    )
    file_path = _snapshot_root() / f"{snapshot_id}.json.gz"

    if save and not file_path.exists():
        with gzip.open(file_path, "wb", compresslevel=6) as handle:
            handle.write(raw)

    warnings: list[str] = []
    if len(history.candles) < count:
        warnings.append(
            f"MT5 returned {len(history.candles)} candles from the "
            f"requested {count}. Increase 'Max bars in chart' in MT5 "
            "before creating a larger snapshot."
        )

    warnings.append(
        "Timestamp normalization: "
        f"mode={history.timestamp_mode}, "
        f"server_timezone={history.server_timezone or 'none'}, "
        f"detected_offset_hours={history.detected_offset_hours}."
    )

    return FrozenHistorySnapshot(
        snapshot_id=snapshot_id,
        sha256=digest,
        file_path=file_path,
        history=history,
        created=True,
        requested_candles=count,
        warnings=warnings,
    )


def load_snapshot(snapshot_id: str) -> FrozenHistorySnapshot:
    file_path = _snapshot_root() / f"{snapshot_id}.json.gz"
    if not file_path.exists():
        raise MT5HistoryError(
            f"Research snapshot was not found: {snapshot_id}"
        )

    with gzip.open(file_path, "rb") as handle:
        raw = handle.read()

    digest = hashlib.sha256(raw).hexdigest()
    payload = json.loads(raw.decode("utf-8"))
    candles = [
        Candle.model_validate(item)
        for item in payload["candles"]
    ]

    if len(candles) < 200:
        raise MT5HistoryError(
            "Saved research snapshot contains fewer than 200 candles."
        )

    history = MT5HistoryBatch(
        symbol=str(payload["symbol"]),
        timeframe=str(payload["timeframe"]),
        candles=candles,
        server=str(payload["server"]),
        first_candle_at=datetime.fromisoformat(
            str(payload["first_candle_at"])
        ),
        last_candle_at=datetime.fromisoformat(
            str(payload["last_candle_at"])
        ),
        point=float(payload["point"]),
        digits=int(payload["digits"]),
        current_spread_points=float(
            payload["current_spread_points"]
        ),
        timestamp_mode=str(
            payload.get("timestamp_mode", "LEGACY_UNKNOWN")
        ),
        server_timezone=(
            str(payload["server_timezone"])
            if payload.get("server_timezone")
            else None
        ),
        detected_offset_hours=float(
            payload.get("detected_offset_hours", 0.0)
        ),
    )

    warnings: list[str] = []
    if int(payload.get("format_version", 1)) < 2:
        warnings.append(
            "This is a legacy snapshot created before MT5 timestamp "
            "normalization. Do not use it for session-filter research."
        )

    return FrozenHistorySnapshot(
        snapshot_id=snapshot_id,
        sha256=digest,
        file_path=file_path,
        history=history,
        created=False,
        requested_candles=int(
            payload.get("requested_candles", len(candles))
        ),
        warnings=warnings,
    )


def get_snapshot(
    *,
    symbol: str,
    timeframe: str,
    count: int,
    snapshot_id: str | None,
    save: bool,
) -> FrozenHistorySnapshot:
    if snapshot_id:
        snapshot = load_snapshot(snapshot_id)

        if snapshot.history.symbol.upper() != symbol.upper():
            raise MT5HistoryError(
                f"Snapshot symbol {snapshot.history.symbol} does not "
                f"match requested {symbol}."
            )

        if snapshot.history.timeframe.upper() != timeframe.upper():
            raise MT5HistoryError(
                f"Snapshot timeframe {snapshot.history.timeframe} does "
                f"not match requested {timeframe}."
            )

        if snapshot.history.timestamp_mode == "LEGACY_UNKNOWN":
            raise MT5HistoryError(
                "The requested snapshot predates MT5 timestamp "
                "normalization. Create a new snapshot instead of reusing it."
            )

        return snapshot

    return create_snapshot(
        symbol=symbol,
        timeframe=timeframe,
        count=count,
        save=save,
    )
