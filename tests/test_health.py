"""
tests/test_health.py — Tests for GET /health and GET /health/ready.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import asyncpg


def test_health_ok(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_health_ready_ok(client):
    resp = client.get("/health/ready")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ready"}


def test_health_ready_503_on_db_error(app, db_pool):
    class _FailingContext:
        async def __aenter__(self):
            raise asyncpg.PostgresError("simulated failure")

        async def __aexit__(self, *args):
            pass

    mock_pool = MagicMock()
    mock_pool.acquire = MagicMock(return_value=_FailingContext())
    app.state.db = mock_pool

    try:
        from fastapi.testclient import TestClient

        c = TestClient(app, raise_server_exceptions=False)
        resp = c.get("/health/ready")
        assert resp.status_code == 503
    finally:
        app.state.db = db_pool
