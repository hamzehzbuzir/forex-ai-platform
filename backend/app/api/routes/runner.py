from uuid import UUID

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select

from app.api.deps import CurrentAdmin, DatabaseSession
from app.api.routes.mt5_accounts import owned_account
from app.models.mt5_account import MT5Account
from app.services import runner_control
from app.services.runner_control import (
    RunnerControlError,
    RunnerStatus,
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
    account_id: str | None = None
    terminal_path: str | None = None


class RunnerStartRequest(BaseModel):
    account_id: UUID | None = None


class RunnerStopRequest(BaseModel):
    account_id: UUID | None = None


def _to_response(status_obj: RunnerStatus) -> RunnerStatusResponse:
    return RunnerStatusResponse(
        running=status_obj.running,
        pid=status_obj.pid,
        log_file=status_obj.log_file,
        account_id=status_obj.account_id,
        terminal_path=status_obj.terminal_path,
    )


@router.get(
    "/status",
    response_model=RunnerStatusResponse,
)
async def runner_status(
    current_admin: CurrentAdmin,
    db: DatabaseSession,
    account_id: UUID | None = None,
) -> RunnerStatusResponse:
    account_id_str = None

    if account_id is not None:
        await owned_account(
            db,
            user_id=current_admin.id,
            account_id=account_id,
        )
        account_id_str = str(account_id)

    return _to_response(get_status(account_id=account_id_str))


@router.get(
    "/status/all",
    response_model=list[RunnerStatusResponse],
)
async def runner_status_all(
    current_admin: CurrentAdmin,
    db: DatabaseSession,
) -> list[RunnerStatusResponse]:
    owned_ids_result = await db.execute(
        select(MT5Account.id).where(
            MT5Account.user_id == current_admin.id,
        )
    )
    owned_ids = {str(row) for row in owned_ids_result.scalars().all()}

    return [
        _to_response(status_obj)
        for status_obj in runner_control.list_running()
        if status_obj.account_id in owned_ids
    ]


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
    terminal_path = None

    if payload.account_id is not None:
        # Ownership check: even an admin may only start the runner against
        # an MT5 account that actually belongs to their own account.
        account = await owned_account(
            db,
            user_id=current_admin.id,
            account_id=payload.account_id,
        )
        account_id_str = str(payload.account_id)
        terminal_path = account.terminal_path

    try:
        result = start_runner(
            account_id=account_id_str,
            terminal_path=terminal_path,
        )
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
    current_admin: CurrentAdmin,
    db: DatabaseSession,
    payload: RunnerStopRequest = RunnerStopRequest(),
) -> RunnerStatusResponse:
    account_id_str = None

    if payload.account_id is not None:
        await owned_account(
            db,
            user_id=current_admin.id,
            account_id=payload.account_id,
        )
        account_id_str = str(payload.account_id)

    try:
        stop_runner(account_id=account_id_str)
    except RunnerControlError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    return _to_response(get_status(account_id=account_id_str))
