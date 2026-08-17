from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from hmac import compare_digest

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

import app.models  # noqa: F401
from app.api.router import api_router
from app.core.config import settings
from app.core.rate_limit import RateLimitMiddleware
from app.database.session import (
    create_tables,
    dispose_engine,
)


@asynccontextmanager
async def lifespan(
    _app: FastAPI,
) -> AsyncIterator[None]:
    if settings.auto_create_tables:
        await create_tables()

    yield

    await dispose_engine()


app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    description=(
        "Secure multi-user backend starter for "
        "ForexAI, subscriptions, and MT5 account "
        "metadata."
    ),
    debug=settings.debug,
    lifespan=lifespan,
    docs_url=None if settings.is_production else "/docs",
    redoc_url=None if settings.is_production else "/redoc",
    openapi_url=None if settings.is_production else "/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = (
            "camera=(), microphone=(), geolocation=()"
        )
        if settings.is_production:
            response.headers["Strict-Transport-Security"] = (
                "max-age=31536000; includeSubDomains"
            )
        return response


class AppProxyOnlyMiddleware(BaseHTTPMiddleware):
    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        if not settings.is_production:
            return await call_next(request)

        health_path = f"{settings.api_v1_prefix}/health"
        if (
            request.url.path.startswith(f"{settings.api_v1_prefix}/")
            and request.url.path != health_path
        ):
            supplied_secret = request.headers.get(
                "X-ForexAI-Proxy-Secret",
                "",
            )
            expected_secret = settings.app_proxy_secret or ""
            if not expected_secret or not compare_digest(
                supplied_secret,
                expected_secret,
            ):
                return JSONResponse(
                    status_code=403,
                    content={
                        "detail": "Direct API access is not allowed."
                    },
                )

        return await call_next(request)


app.add_middleware(AppProxyOnlyMiddleware)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(RateLimitMiddleware, enabled=settings.is_production)

app.include_router(
    api_router,
    prefix=settings.api_v1_prefix,
)


@app.get("/", tags=["Root"])
async def root() -> dict[str, str]:
    return {
        "name": settings.app_name,
        "status": "READY",
        "docs": "/docs",
        "health": (
            f"{settings.api_v1_prefix}/health"
        ),
    }
