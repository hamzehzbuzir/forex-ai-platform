import pytest
from pydantic import ValidationError

from app.core.config import Settings


def _safe_production_settings() -> dict:
    return {
        "app_env": "production",
        "debug": False,
        "database_url": (
            "postgresql+asyncpg://forexai:strong-password@db.example.com/forexai"
        ),
        "auto_create_tables": False,
        "jwt_secret_key": "j" * 64,
        "app_encryption_key": "e" * 44,
        "frontend_origins": "https://app.example.com",
        "mt5_connector_mode": "real",
        "refresh_cookie_secure": True,
        "refresh_cookie_samesite": "none",
        "expose_refresh_token": False,
        "first_admin_email": "admin@example.com",
        "first_admin_password": "A-unique-production-password-123",
    }


def test_safe_production_configuration_is_accepted():
    settings = Settings(
        _env_file=None,
        **_safe_production_settings(),
    )

    assert settings.is_production is True


def test_unsafe_production_configuration_fails_closed():
    values = _safe_production_settings()
    values.update(
        {
            "debug": True,
            "refresh_cookie_secure": False,
            "expose_refresh_token": True,
            "mt5_connector_mode": "mock",
        }
    )

    with pytest.raises(ValidationError, match="Unsafe production configuration"):
        Settings(_env_file=None, **values)
