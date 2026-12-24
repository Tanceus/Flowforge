"""Test setup.

Tests use a temporary SQLite file and fakeredis so the suite does not need
Docker. Set TEST_DATABASE_URL to run the same tests on PostgreSQL, which is
what the application uses. CI does both.
"""

import os
import tempfile
from pathlib import Path

_tmp = tempfile.mkdtemp(prefix="flowforge-tests-")
_sqlite_url = "sqlite:///" + (Path(_tmp) / "test.db").as_posix()
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL") or _sqlite_url
os.environ["JWT_SECRET"] = "test-secret-not-for-production"
os.environ["TESTING"] = "1"
os.environ["SYNC_EXECUTION"] = "1"
os.environ["REDIS_URL"] = "redis://localhost:6379/0"
os.environ["CORS_ORIGINS"] = "http://localhost:5173"

import fakeredis
import pytest
from fastapi.testclient import TestClient

from app.database import Base, engine
from app.main import app
from app.redis_client import set_redis

# Every test drops all tables, so never accept a database that might hold real data.
if engine.dialect.name != "sqlite" and not (engine.url.database or "").endswith("_test"):
    raise RuntimeError("TEST_DATABASE_URL must name a database ending in _test")

set_redis(fakeredis.FakeRedis(decode_responses=True))


@pytest.fixture(autouse=True)
def clean_database():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def user_a(client):
    return _register(client, "ada@example.com")


@pytest.fixture
def user_b(client):
    return _register(client, "grace@example.com")


def _register(client, email, password="password123"):
    response = client.post("/auth/register", json={"email": email, "password": password})
    assert response.status_code == 201, response.text
    return response.json()


def auth(user):
    return {"Authorization": f"Bearer {user['access_token']}"}
