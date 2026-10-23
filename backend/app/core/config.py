from functools import lru_cache
from urllib.parse import parse_qsl, urlencode

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_LIBPQ_SSL_MODES = {"disable", "allow", "prefer", "require", "verify-ca", "verify-full"}


def _translate_libpq_query_params(url: str) -> str:
    # Managed providers (Neon, Supabase, Heroku) hand out libpq-style URLs;
    # SQLAlchemy forwards the query string to asyncpg.connect(), which
    # rejects `sslmode` and `channel_binding` as unknown keyword arguments.
    base, separator, query = url.partition("?")
    if not separator or not base.startswith("postgresql+asyncpg://"):
        return url
    params: list[tuple[str, str]] = []
    for key, value in parse_qsl(query, keep_blank_values=True):
        if key == "sslmode":
            params.append(("ssl", value if value in _LIBPQ_SSL_MODES else "require"))
        elif key != "channel_binding":
            params.append((key, value))
    return f"{base}?{urlencode(params)}" if params else base


class Settings(BaseSettings):
    app_name: str = "ForexAI Backend"
    app_env: str = "development"
    debug: bool = False
    # Full SQLAlchemy SQL-statement echo is extremely noisy and adds real
    # per-request overhead - especially under the realtime SSE endpoint's
    # poll loop, which re-runs a multi-subquery "did anything change"
    # check every few seconds. It used to be tied to DEBUG (which also
    # gates FastAPI's traceback mode), so any local dev session with
    # DEBUG=true paid this cost on every single query. Split out so SQL
    # echo can stay off by default while DEBUG stays on for tracebacks.
    sql_echo: bool = False
    api_v1_prefix: str = "/api/v1"

    database_url: str = (
        "postgresql+asyncpg://forexai:forexai_dev_password@localhost:5432/forexai"
    )
    auto_create_tables: bool = False

    jwt_secret_key: str = Field(min_length=32)
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = Field(default=30, ge=5, le=1440)
    refresh_token_expire_days: int = Field(default=30, ge=1, le=365)
    refresh_cookie_name: str = "forexai_refresh"
    refresh_cookie_secure: bool = False
    refresh_cookie_samesite: str = "lax"
    expose_refresh_token: bool = True

    app_encryption_key: str = Field(min_length=32)

    frontend_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    app_proxy_secret: str | None = None
    mt5_connector_mode: str = "mock"

    first_admin_email: str = "admin@forexai.local"
    first_admin_password: str = "ChangeMe123!"
    first_admin_full_name: str = "ForexAI Administrator"

    # Falcon shadow advisor: a Kronos forecast plus an optional Claude review
    # for every trade candidate, stored in ai_shadow_opinions. "shadow" only
    # records the opinion - it never blocks, places or sizes a trade.
    falcon_mode: str = "off"
    kronos_api_url: str | None = None
    kronos_api_key: str | None = None
    kronos_timeout_seconds: float = Field(default=45.0, gt=0, le=300)
    kronos_paths: int = Field(default=16, ge=2, le=32)
    kronos_horizon_bars: int = Field(default=24, ge=1, le=48)
    kronos_lookback_bars: int = Field(default=256, ge=64, le=512)
    # Kronos AGREEs only when its win probability clears break-even by this.
    falcon_agree_margin: float = Field(default=0.05, ge=0, le=0.5)
    # The Claude review runs only when a key is configured and Kronos agrees.
    anthropic_api_key: str | None = None
    falcon_claude_model: str = "claude-opus-5-5"
    falcon_claude_effort: str = "low"
    falcon_claude_daily_budget_usd: float = Field(default=0.65, ge=0, le=100)

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    @field_validator("api_v1_prefix")
    @classmethod
    def normalize_api_prefix(cls, value: str) -> str:
        value = value.strip()
        if not value.startswith("/"):
            value = f"/{value}"
        return value.rstrip("/")

    @field_validator("database_url")
    @classmethod
    def normalize_database_url(cls, value: str) -> str:
        """Convert managed PostgreSQL URLs to SQLAlchemy's async driver URL."""
        normalized = value.strip()
        if normalized.startswith("postgres://"):
            normalized = "postgresql+asyncpg://" + normalized.removeprefix("postgres://")
        elif normalized.startswith("postgresql://"):
            normalized = "postgresql+asyncpg://" + normalized.removeprefix(
                "postgresql://"
            )
        return _translate_libpq_query_params(normalized)

    @field_validator("refresh_cookie_samesite")
    @classmethod
    def validate_cookie_samesite(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in {"lax", "strict", "none"}:
            raise ValueError(
                "REFRESH_COOKIE_SAMESITE must be lax, strict, or none."
            )
        return normalized

    @field_validator("falcon_mode")
    @classmethod
    def validate_falcon_mode(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in {"off", "shadow"}:
            raise ValueError("FALCON_MODE must be off or shadow.")
        return normalized

    @field_validator("falcon_claude_effort")
    @classmethod
    def validate_falcon_claude_effort(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in {"low", "medium", "high", "xhigh", "max"}:
            raise ValueError(
                "FALCON_CLAUDE_EFFORT must be low, medium, high, xhigh, or max."
            )
        return normalized

    @field_validator("mt5_connector_mode")
    @classmethod
    def validate_mt5_connector_mode(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in {"mock", "real", "disabled"}:
            raise ValueError(
                "MT5_CONNECTOR_MODE must be mock, real, or disabled."
            )
        return normalized

    @model_validator(mode="after")
    def validate_production_safety(self) -> "Settings":
        if not self.is_production:
            return self

        problems: list[str] = []

        if self.debug:
            problems.append("DEBUG must be false")
        if self.auto_create_tables:
            problems.append("AUTO_CREATE_TABLES must be false; run migrations instead")
        if not self.database_url.startswith("postgresql+asyncpg://"):
            problems.append("DATABASE_URL must use PostgreSQL with asyncpg")
        if "localhost" in self.database_url or "forexai_dev_password" in self.database_url:
            problems.append("DATABASE_URL must not use local/default credentials")
        if any(
            origin.startswith("http://")
            or "localhost" in origin
            or "127.0.0.1" in origin
            for origin in self.cors_origins
        ):
            problems.append("FRONTEND_ORIGINS must contain only deployed HTTPS origins")
        if not self.app_proxy_secret or len(self.app_proxy_secret) < 32:
            problems.append("APP_PROXY_SECRET must contain at least 32 characters")
        if not self.refresh_cookie_secure:
            problems.append("REFRESH_COOKIE_SECURE must be true")
        if self.expose_refresh_token:
            problems.append("EXPOSE_REFRESH_TOKEN must be false")
        if self.mt5_connector_mode == "mock":
            problems.append("MT5_CONNECTOR_MODE must not be mock")
        if problems:
            raise ValueError(
                "Unsafe production configuration: " + "; ".join(problems)
            )

        return self

    @property
    def cors_origins(self) -> list[str]:
        return [
            origin.strip()
            for origin in self.frontend_origins.split(",")
            if origin.strip()
        ]

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
