from fastapi import APIRouter

from app.api.routes import (
    admin,
    ai,
    auth,
    backtesting,
    falcon,
    health,
    mt5_accounts,
    notifications,
    realtime,
    runner,
    runtime_ai,
    shadow_mode,
    strategy_v21,
    strategy_v22,
    trend_momentum,
    trend_momentum_research,
    users,
)

api_router = APIRouter()

api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(mt5_accounts.router)
api_router.include_router(realtime.router)
api_router.include_router(ai.router)
api_router.include_router(backtesting.router)
api_router.include_router(admin.router)
api_router.include_router(falcon.router)
api_router.include_router(strategy_v21.router)
api_router.include_router(strategy_v22.router)
api_router.include_router(trend_momentum.router)
api_router.include_router(trend_momentum_research.router)
api_router.include_router(shadow_mode.router)
api_router.include_router(runtime_ai.router)
api_router.include_router(runner.router)
api_router.include_router(notifications.router)
