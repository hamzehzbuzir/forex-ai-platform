from fastapi import APIRouter

from app.api.routes import (
    backtesting,
    admin,
    ai,
    auth,
    health,
    mt5_accounts,
    users,
)

api_router = APIRouter()

api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(mt5_accounts.router)
api_router.include_router(ai.router)
api_router.include_router(backtesting.router)
api_router.include_router(admin.router)

from app.api.routes import strategy_v21
api_router.include_router(strategy_v21.router)

from app.api.routes import strategy_v22
api_router.include_router(strategy_v22.router)

from app.api.routes import trend_momentum
api_router.include_router(trend_momentum.router)

from app.api.routes import trend_momentum_research
api_router.include_router(trend_momentum_research.router)

from app.api.routes import shadow_mode
api_router.include_router(shadow_mode.router)




# RUNTIME_AI_REAL_DECISIONS_V1
from app.api.routes import runtime_ai as runtime_ai_routes

api_router.include_router(
    runtime_ai_routes.router
)