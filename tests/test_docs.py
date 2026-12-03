"""
tests/test_docs.py — Verify /docs, /redoc, and /openapi.json are only enabled in dev.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from message487.config import get_settings
from message487.main import create_app


def test_docs_disabled_outside_dev(monkeypatch):
    monkeypatch.setenv("ENV", "production")
    get_settings.cache_clear()
    try:
        test_app = create_app()
        c = TestClient(test_app)
        assert c.get("/docs").status_code == 404
        assert c.get("/redoc").status_code == 404
        assert c.get("/openapi.json").status_code == 404
    finally:
        monkeypatch.delenv("ENV", raising=False)
        get_settings.cache_clear()


def test_docs_enabled_in_dev(monkeypatch):
    monkeypatch.setenv("ENV", "dev")
    get_settings.cache_clear()
    try:
        test_app = create_app()
        c = TestClient(test_app)
        assert c.get("/docs").status_code == 200
        assert c.get("/redoc").status_code == 200
        assert c.get("/openapi.json").status_code == 200
    finally:
        monkeypatch.delenv("ENV", raising=False)
        get_settings.cache_clear()
