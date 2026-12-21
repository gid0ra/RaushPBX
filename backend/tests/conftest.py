import os

import pytest
from fastapi.testclient import TestClient

from rpbx.config import Settings
from rpbx.main import create_app

TEST_DATABASE_URL = os.environ.get("RPBX_TEST_DATABASE_URL")
TEST_REDIS_URL = os.environ.get("RPBX_TEST_REDIS_URL")


def pytest_collection_modifyitems(config, items):
    if TEST_DATABASE_URL and TEST_REDIS_URL:
        return
    skip = pytest.mark.skip(reason="RPBX_TEST_DATABASE_URL / RPBX_TEST_REDIS_URL not set")
    for item in items:
        if "integration" in item.keywords:
            item.add_marker(skip)


@pytest.fixture
def settings() -> Settings:
    return Settings(
        environment="test",
        log_level="warning",
        database_url=TEST_DATABASE_URL or "postgresql+asyncpg://rpbx@127.0.0.1:1/none",
        redis_url=TEST_REDIS_URL or "redis://127.0.0.1:1/0",
        secret_key="test-secret-key-0123456789abcdefghijklmnop",
    )


@pytest.fixture
def app(settings):
    return create_app(settings)


@pytest.fixture
def client(app):
    with TestClient(app) as c:
        yield c
