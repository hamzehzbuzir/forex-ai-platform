import os
from pathlib import Path

TEST_DB = Path(__file__).parent / "test_forexai.db"

if TEST_DB.exists():
    TEST_DB.unlink()

os.environ["DATABASE_URL"] = (
    f"sqlite+aiosqlite:///{TEST_DB.as_posix()}"
)
os.environ["AUTO_CREATE_TABLES"] = "true"
os.environ["JWT_SECRET_KEY"] = (
    "test-secret-key-that-is-long-enough-123456789"
)
os.environ["APP_ENCRYPTION_KEY"] = (
    "sv5pSQkjlQzNsf5oGltrQ-DRPjHUGStvrkDUzRq9o1I="
)
os.environ["MT5_CONNECTOR_MODE"] = "mock"

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client
