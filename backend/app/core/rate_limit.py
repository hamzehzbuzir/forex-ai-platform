"""In-memory per-client rate limiting, focused on auth-sensitive endpoints.

This limiter is process-local: state lives in this worker's memory, so it
resets on restart and is NOT shared across multiple backend processes or
horizontally-scaled instances. That is an accepted, documented limitation -
good enough to blunt single-process brute-force / credential-stuffing
attempts against auth endpoints today, but a correct multi-instance
deployment needs a shared store (e.g. Redis) instead of this middleware.
"""
from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp


@dataclass
class RateLimitRule:
    path_prefix: str
    limit: int
    window_seconds: float


@dataclass
class _Bucket:
    tokens: float
    last_refill: float


# Auth endpoints are the classic brute-force / credential-stuffing target,
# so they get tighter limits than the general API traffic.
DEFAULT_RULES: tuple[RateLimitRule, ...] = (
    RateLimitRule("/api/v1/auth/login", limit=10, window_seconds=60.0),
    RateLimitRule("/api/v1/auth/token", limit=10, window_seconds=60.0),
    RateLimitRule("/api/v1/auth/register", limit=5, window_seconds=60.0),
    RateLimitRule("/api/v1/auth/refresh", limit=20, window_seconds=60.0),
)

DEFAULT_GLOBAL_LIMIT = 300
DEFAULT_GLOBAL_WINDOW_SECONDS = 60.0

# Buckets that have sat completely full (i.e. unused) for longer than this
# are evicted so a stream of distinct client IPs can't grow the in-memory
# bucket table without bound.
_PRUNE_AFTER_SECONDS = 3600.0
_PRUNE_EVERY_N_REQUESTS = 500


def _client_key(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(
        self,
        app: ASGIApp,
        *,
        rules: tuple[RateLimitRule, ...] = DEFAULT_RULES,
        global_limit: int = DEFAULT_GLOBAL_LIMIT,
        global_window_seconds: float = DEFAULT_GLOBAL_WINDOW_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        enabled: bool = True,
    ) -> None:
        super().__init__(app)
        self._rules = rules
        self._global_limit = global_limit
        self._global_window_seconds = global_window_seconds
        self._clock = clock
        self._enabled = enabled
        self._buckets: dict[tuple[str, str], _Bucket] = {}
        self._request_count = 0

    def _rule_for(self, path: str) -> RateLimitRule:
        for rule in self._rules:
            if path.startswith(rule.path_prefix):
                return rule
        return RateLimitRule(
            path_prefix="__global__",
            limit=self._global_limit,
            window_seconds=self._global_window_seconds,
        )

    def _prune(self, now: float) -> None:
        stale = [
            key
            for key, bucket in self._buckets.items()
            if bucket.tokens >= 0 and now - bucket.last_refill > _PRUNE_AFTER_SECONDS
        ]
        for key in stale:
            del self._buckets[key]

    def _consume(
        self, key: tuple[str, str], limit: int, window_seconds: float
    ) -> tuple[bool, float]:
        now = self._clock()
        self._request_count += 1
        if self._request_count % _PRUNE_EVERY_N_REQUESTS == 0:
            self._prune(now)

        refill_rate = limit / window_seconds
        bucket = self._buckets.get(key)
        if bucket is None:
            self._buckets[key] = _Bucket(tokens=limit - 1, last_refill=now)
            return True, 0.0

        elapsed = max(0.0, now - bucket.last_refill)
        bucket.tokens = min(limit, bucket.tokens + elapsed * refill_rate)
        bucket.last_refill = now

        if bucket.tokens >= 1.0:
            bucket.tokens -= 1.0
            return True, 0.0

        retry_after = (1.0 - bucket.tokens) / refill_rate
        return False, retry_after

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        if not self._enabled:
            return await call_next(request)

        rule = self._rule_for(request.url.path)
        client_key = _client_key(request)
        allowed, retry_after = self._consume(
            (client_key, rule.path_prefix), rule.limit, rule.window_seconds
        )

        if not allowed:
            return JSONResponse(
                status_code=429,
                content={"detail": "Too many requests. Please try again later."},
                headers={"Retry-After": str(max(1, int(retry_after) + 1))},
            )

        return await call_next(request)
