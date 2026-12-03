"""
tests/conftest.py — Shared pytest fixtures.

Provides an isolated test database and a FastAPI TestClient wired to it.
Uses a real PostgreSQL database created specifically for tests.

Design note: We create one asyncpg pool per test function (not session-scoped)
to avoid "attached to different loop" issues with pytest-asyncio on Python 3.14.
The pool creation overhead is acceptable for this test count.
"""

from __future__ import annotations

import asyncio
import os

import asyncpg
import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient
from httpx import AsyncClient, ASGITransport

# ── Test database config ──────────────────────────────────────────────────────
TEST_DB_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql://message487:message487@localhost:5433/message487_test",
)
TEST_API_KEY = "test-api-key-supersecret"

# ── Patch settings before importing the app ───────────────────────────────────
os.environ["API_KEY"] = TEST_API_KEY
os.environ["DATABASE_URL"] = TEST_DB_URL

ALEMBIC_INI_PATH = os.path.join(os.path.dirname(__file__), "..", "alembic.ini")


@pytest.fixture(scope="session", autouse=True)
def apply_alembic_migrations():
    """Apply Alembic migrations once per test session against TEST_DB_URL."""
    cfg = AlembicConfig(ALEMBIC_INI_PATH)
    command.upgrade(cfg, "head")


def _run(coro):
    """Run a coroutine synchronously in the active event loop."""
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    return loop.run_until_complete(coro)


async def _setup_pool() -> asyncpg.Pool:
    return await asyncpg.create_pool(TEST_DB_URL, min_size=1, max_size=5)


async def _truncate(pool: asyncpg.Pool) -> None:
    async with pool.acquire() as conn:
        await conn.execute(
            "TRUNCATE TABLE events RESTART IDENTITY CASCADE"
        )


async def _close_pool(pool: asyncpg.Pool) -> None:
    await pool.close()


# ── Fixtures ───────────────────────────────────────────────────────────────────

async def _init_pool():
    pool = await _setup_pool()
    await _truncate(pool)
    return pool


@pytest.fixture()
def db_pool():
    """Create a fresh asyncpg pool per test, apply migration, yield, then close."""
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    pool = loop.run_until_complete(_init_pool())
    try:
        yield pool
    finally:
        loop.run_until_complete(_close_pool(pool))
        loop.close()
        asyncio.set_event_loop(None)


@pytest.fixture()
def app(db_pool):
    """Return the FastAPI app with the test DB pool injected."""
    from message487.config import get_settings
    get_settings.cache_clear()

    os.environ["API_KEY"] = TEST_API_KEY
    os.environ["DATABASE_URL"] = TEST_DB_URL

    from message487.main import create_app
    _app = create_app()
    _app.state.db = db_pool
    return _app


@pytest.fixture()
def client(app):
    """Synchronous HTTPX TestClient."""
    with TestClient(app, raise_server_exceptions=True) as c:
        yield c


@pytest_asyncio.fixture()
async def async_client(app):
    """Async HTTPX client."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        yield ac
