import pytest
from fastapi.testclient import TestClient

from rpbx.config import Settings
from rpbx.main import create_app


@pytest.fixture
def settings() -> Settings:
    return Settings(environment="test", log_level="warning")


@pytest.fixture
def client(settings: Settings) -> TestClient:
    return TestClient(create_app(settings))
