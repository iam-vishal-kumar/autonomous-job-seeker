"""Tests run against a real PostgreSQL server and a Redis server (see scripts/dev_services.py).

Two things are stand-ins, and are named so: `FakeGemini` answers in place of the Gemini API, and `FakeSource` in
place of the job sites. MCP calls go through real servers over authenticated HTTP.
"""

import os
import socket
import threading
import time
import uuid

import psycopg
import pytest

WORKER = os.environ.get("PYTEST_XDIST_WORKER", "gw0")
DATABASE = f"careersync_test_{WORKER}"
SERVER = os.environ.get("TEST_POSTGRES_URL", "postgresql://careersync:careersync@127.0.0.1:5432")
REDIS = os.environ.get("TEST_REDIS_URL", "redis://127.0.0.1:6379")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


MCP_PORT = _free_port()
os.environ.update({
    "ENVIRONMENT": "test", "LOG_LEVEL": "ERROR",
    "DATABASE_URL": f"{SERVER.replace('postgresql://', 'postgresql+psycopg://')}/{DATABASE}",
    "REDIS_URL": f"{REDIS}/{1 + int(WORKER.removeprefix('gw')) % 14}",
    "JWT_SECRET": "test-jwt-secret-" + "a" * 32, "MCP_TOKEN_SECRET": "test-mcp-secret-" + "b" * 32,
    "ENCRYPTION_KEY": "test-encryption-key-" + "c" * 32,
    "GEMINI_API_KEY": "", "GEMINI_BASE_URL": "", "GEMINI_MODEL": "gemini-helium",
    "GOOGLE_CLIENT_ID": "", "GOOGLE_CLIENT_SECRET": "", "MICROSOFT_CLIENT_ID": "", "MICROSOFT_CLIENT_SECRET": "",
    "ADZUNA_APP_ID": "", "ADZUNA_APP_KEY": "", "USAJOBS_EMAIL": "", "USAJOBS_API_KEY": "", "GREENHOUSE_SUBMIT_KEYS": "{}",
    "AUTH_RATE_LIMIT_PER_MINUTE": "10", "RATE_LIMIT_PER_MINUTE": "240", "MCP_TRANSPORT": "http", "MCP_HTTP_BASE_URL": f"http://127.0.0.1:{MCP_PORT}",
    "FRONTEND_URL": "http://localhost:3000", "PUBLIC_API_URL": "http://localhost:3000", "CORS_ORIGINS": "http://localhost:3000",
})  # fmt: skip

from fastapi.testclient import TestClient  # noqa: E402

import app.workers.tasks  # noqa: E402, F401 - registers the tasks
from app.ai import client as ai_client  # noqa: E402
from app.cli import migrate  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.db import get_engine, session_scope  # noqa: E402
from app.core.redis import get_redis  # noqa: E402
from app.main import app as api  # noqa: E402
from app.models import Base  # noqa: E402
from app.providers.registry import PROVIDERS  # noqa: E402
from app.services import jobs as job_service  # noqa: E402
from app.workers.celery_app import celery_app  # noqa: E402
from tests.fakes import FakeGemini, FakeSource  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def database():
    try:
        with psycopg.connect(f"{SERVER}/postgres", autocommit=True, connect_timeout=5) as conn:
            if not conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (DATABASE,)).fetchone():
                conn.execute(f'CREATE DATABASE "{DATABASE}"')  # kept for the next run; every test clears it
    except psycopg.OperationalError as exc:
        pytest.exit(
            f"PostgreSQL is not reachable. Start it with: uv run python scripts/dev_services.py\n{exc}",
            returncode=3,
        )
    migrate()
    yield
    get_engine().dispose()


@pytest.fixture(scope="session")
def mcp_http(database):
    import uvicorn

    from app.mcp_servers.__main__ import http_app
    from app.mcp_servers.catalog import SERVERS

    server = uvicorn.Server(uvicorn.Config(http_app(list(SERVERS)), port=MCP_PORT, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.05)
    yield get_settings().mcp_http_base_url
    server.should_exit = True
    thread.join(5)


@pytest.fixture(autouse=True)
def clean(database, monkeypatch, tmp_path):
    """Every test starts with empty tables and its own upload folder."""
    with get_engine().begin() as conn:
        for table in reversed(Base.metadata.sorted_tables):
            conn.execute(table.delete())
    get_redis().flushdb()
    monkeypatch.setattr(get_settings(), "upload_dir", tmp_path / "uploads")
    monkeypatch.setitem(celery_app.conf, "task_always_eager", True)
    # No test may reach a real job site.
    for key in list(PROVIDERS):
        monkeypatch.delitem(PROVIDERS, key)
    yield


@pytest.fixture
def source(monkeypatch) -> FakeSource:
    fake = FakeSource()
    monkeypatch.setitem(PROVIDERS, fake.key, fake)
    return fake


@pytest.fixture(scope="session")
def _gemini_server():
    server = FakeGemini()
    yield server
    server.stop()


@pytest.fixture
def gemini(_gemini_server, monkeypatch) -> FakeGemini:
    _gemini_server.reset()
    settings = get_settings()
    monkeypatch.setattr(settings, "gemini_api_key", "test-key")
    monkeypatch.setattr(settings, "gemini_retry_seconds", 0.05)
    monkeypatch.setattr(settings, "gemini_base_url", _gemini_server.url)
    ai_client._client.cache_clear()
    yield _gemini_server
    ai_client._client.cache_clear()


@pytest.fixture
def client():
    with TestClient(api, raise_server_exceptions=False) as c:
        yield c


class Account:
    """A signed-in user, with its own cookies."""

    def __init__(self, email: str | None = None, name: str = "Asha Verma"):
        self.http = TestClient(api, raise_server_exceptions=False)
        self.email, self.password = email or f"{uuid.uuid4().hex[:10]}@example.com", "correct-horse-1"
        body = {"email": self.email, "password": self.password, "full_name": name}
        response = self.http.post("/api/v1/auth/register", json=body)
        assert response.status_code == 201, response.text
        self.id = uuid.UUID(response.json()["user"]["id"])
        self.http.headers["Authorization"] = f"Bearer {response.json()['access_token']}"
        get_redis().flushdb()  # sign-ups by other accounts do not count against this one

    def __call__(self, method: str, path: str, expect: int | None = None, **kwargs):
        response = self.http.request(method, f"/api/v1{path}", **kwargs)
        if expect is not None:
            assert response.status_code == expect, f"{method} {path}: {response.status_code} {response.text}"
        return (
            response.json()
            if response.content and "json" in response.headers.get("content-type", "")
            else response
        )

    def fill_profile(self) -> "Account":
        self("PATCH", "/profile", 200, json={
            "headline": "Backend developer", "phone": "+91 98765 43210", "location": "Pune, India",
            "summary": "Backend developer who builds APIs.", "target_roles": ["Python Developer"],
            "preferred_locations": ["Pune"], "work_modes": ["remote", "hybrid"], "experience_level": "mid"})  # fmt: skip
        for skill in ("Python", "FastAPI", "PostgreSQL", "Docker", "REST APIs"):
            self("POST", "/skills", 201, json={"name": skill})
        self("POST", "/experience", 201, json={
            "company": "Acme Labs", "position": "Software Engineer", "start_date": "2022-01-01", "employment_type": "full_time",
            "responsibilities": ["Built REST APIs with FastAPI"], "achievements": ["Cut response time by 40%"]})  # fmt: skip
        self(
            "POST",
            "/education",
            201,
            json={"degree": "B.Tech", "branch": "Computer Science", "university": "Pune University"},
        )
        return self


@pytest.fixture
def user() -> Account:
    return Account()


@pytest.fixture
def seeker(user) -> Account:
    """A user with a usable profile."""
    return user.fill_profile()


@pytest.fixture
def other() -> Account:
    return Account(name="Other Person")


@pytest.fixture
def job_ids(source) -> list[str]:
    """Listings stored through the normal discovery path."""
    with session_scope() as db:
        return [str(i) for i in job_service.discover_jobs(db, job_service.JobQuery()).job_ids]
