from fastapi import APIRouter
from sqlalchemy import text

from app.api.deps import DatabaseSession
from app.core.config import settings
from app.schemas.common import HealthResponse

router = APIRouter(
    prefix="/health",
    tags=["Health"],
)


@router.get("", response_model=HealthResponse)
async def health_check(
    db: DatabaseSession,
) -> HealthResponse:
    await db.execute(text("SELECT 1"))

    return HealthResponse(
        status="READY",
        database="CONNECTED",
        environment=settings.app_env,
        mt5_connect_available=(
            settings.mt5_connector_mode.strip().lower() != "disabled"
        ),
    )
