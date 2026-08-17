from uuid import UUID

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

from app.api.deps import CurrentAdmin, DatabaseSession
from app.api.routes.mt5_accounts import owned_account
from app.services.runner_control import (
    RunnerControlError,
    get_status,
    start_runner,
    stop_runner,
)

router = APIRouter(
    prefix="/runner",
    tags=["Runner"],
)


class RunnerStatusResponse(BaseModel):
    running: bool
    pid: int | None
    log_file: str | None


class RunnerStartRequest(BaseModel):
    account_id: UUID | None = None


def _to_response(status_obj) -> RunnerStatusResponse:
    return RunnerStatusResponse(
        running=status_obj.running,
        pid=status_obj.pid,
        log_file=status_obj.log_file,
    )


@router.get(
    "/status",
    response_model=RunnerStatusResponse,
)
async def runner_status(
    _current_admin: CurrentAdmin,
) -> RunnerStatusResponse:
    return _to_response(get_status())


@router.post(
    "/start",
    response_model=RunnerStatusResponse,
)
async def runner_start(
    payload: RunnerStartRequest,
    current_admin: CurrentAdmin,
    db: DatabaseSession,
) -> RunnerStatusResponse:
    account_id_str = None

    if payload.account_id is not None:
        # Ownership check: even an admin may only start the runner against
        # an MT5 account that actually belongs to their own account.
        await owned_account(
            db,
            user_id=current_admin.id,
            account_id=payload.account_id,
        )
        account_id_str = str(payload.account_id)

    try:
        result = start_runner(account_id=account_id_str)
    except RunnerControlError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    return _to_response(result)


@router.post(
    "/stop",
    response_model=RunnerStatusResponse,
)
async def runner_stop(
    _current_admin: CurrentAdmin,
) -> RunnerStatusResponse:
    try:
        stop_runner()
    except RunnerControlError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    return _to_response(get_status())
