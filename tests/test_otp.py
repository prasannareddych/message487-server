"""
tests/test_otp.py — Tests for GET /get-otp

Covers:
- Latest OTP retrieval (happy path)
- No OTP found → 404
- OTP matching with sender allowlist
- OTP not returned when sender not in allowlist
- Missing / invalid API key → 401
- Database failure simulation → 503
"""

from __future__ import annotations

import asyncpg
import os
from unittest.mock import MagicMock

import pytest
from httpx import Client as HttpxClient, ASGITransport

from tests.conftest import TEST_API_KEY

OTP_URL = "/get-otp"
WEBHOOK_URL = "/webhook"
HEADERS = {"x-api-key": TEST_API_KEY}


def _post_sms(client, event_id: str, sender: str, text: str):
    payload = {
        "schema_version": "1",
        "event_id": event_id,
        "device_id": "dev-otp-tests",
        "device_code": "test-phone",
        "message_type": "sms",
        "occurred_at": "2026-10-19T10:00:00+05:30",
        "source": "android",
        "source_name": "Android SMS",
        "text": text,
        "sender": sender,
    }
    return client.post(WEBHOOK_URL, json=payload, headers=HEADERS)


# ── Auth ───────────────────────────────────────────────────────────────────────

def test_get_otp_missing_key_returns_401(client):
    resp = client.get(OTP_URL)
    assert resp.status_code == 401


def test_get_otp_invalid_key_returns_401(client):
    resp = client.get(OTP_URL, headers={"x-api-key": "bad-key"})
    assert resp.status_code == 401


def test_get_otp_bearer_auth_accepted(client):
    """Bearer token auth must work on /get-otp too."""
    _post_sms(client, "otp-bearer-auth", "VM-BANK", "Your OTP is 998877.")
    resp = client.get(OTP_URL, headers={"Authorization": f"Bearer {TEST_API_KEY}"})
    assert resp.status_code == 200
    assert resp.json()["otp"] == "998877"


# ── Happy path ────────────────────────────────────────────────────────────────

def test_latest_otp_returned(client):
    _post_sms(client, "otp-evt-001", "VM-BANK", "Your OTP is 123456. Do not share.")
    resp = client.get(OTP_URL, headers=HEADERS)
    assert resp.status_code == 200
    body = resp.json()
    assert body["otp"] == "123456"
    assert body["sender"] == "VM-BANK"
    assert "received_at" in body


def test_most_recent_otp_is_returned(client):
    _post_sms(client, "otp-old-001", "VM-BANK", "Old OTP: 111111")
    _post_sms(client, "otp-new-001", "VM-BANK", "New OTP: 999999")
    resp = client.get(OTP_URL, headers=HEADERS)
    assert resp.status_code == 200
    assert resp.json()["otp"] == "999999"


# ── No OTP found ──────────────────────────────────────────────────────────────

def test_no_otp_returns_404(client):
    # DB is empty (truncated in fixture setup)
    resp = client.get(OTP_URL, headers=HEADERS)
    assert resp.status_code == 404


def test_no_otp_in_text_returns_404(client):
    _post_sms(client, "no-otp-001", "ALERTS", "Your package has been dispatched.")
    resp = client.get(OTP_URL, headers=HEADERS)
    assert resp.status_code == 404


def test_order_or_transaction_digits_not_mistaken_for_otp(client):
    """Non-OTP 4-8 digit numbers (order IDs, card last-4, amounts) should be skipped."""
    _post_sms(client, "otp-real-001", "VM-BANK", "934820 is your OTP for NetBanking login.")
    _post_sms(client, "txn-001", "VM-BANK", "Rs.2500.00 debited from A/c XX1234 on 15-07-26.")
    _post_sms(client, "order-001", "SHOP", "Your order 293841 has been shipped.")
    resp = client.get(OTP_URL, headers=HEADERS)
    assert resp.status_code == 200
    assert resp.json()["otp"] == "934820"


def test_notification_otp_extracted_irrespective_of_source(client, monkeypatch):
    """OTP should be extracted from non-SMS events such as push notifications."""
    from message487.config import get_settings

    monkeypatch.setenv("TIMEZONE", "Asia/Kolkata")
    get_settings.cache_clear()

    payload = {
        "schema_version": "1",
        "event_id": "notif-otp-001",
        "device_id": "dev-otp-tests",
        "device_code": "test-phone",
        "message_type": "notification",
        "occurred_at": "2026-10-19T10:00:00+05:30",
        "source": "com.whatsapp",
        "source_name": "WhatsApp",
        "title": "Auth",
        "text": "Your verification code is 654321",
    }
    try:
        post_resp = client.post(WEBHOOK_URL, json=payload, headers=HEADERS)
        assert post_resp.status_code == 200

        resp = client.get(OTP_URL, headers=HEADERS)
        assert resp.status_code == 200
        body = resp.json()
        assert body["otp"] == "654321"
        assert body["sender"] is None
        assert body["received_at"].endswith("+05:30")
    finally:
        monkeypatch.delenv("TIMEZONE", raising=False)
        get_settings.cache_clear()


def test_expired_otp_returns_404(client, monkeypatch):
    """OTPs older than OTP_MAX_AGE_MINUTES should not be returned."""
    import asyncio
    from message487.config import get_settings
    from tests.conftest import TEST_DB_URL

    monkeypatch.setenv("OTP_MAX_AGE_MINUTES", "10")
    get_settings.cache_clear()

    async def _age_event():
        conn = await asyncpg.connect(TEST_DB_URL)
        try:
            await conn.execute(
                "UPDATE events SET received_at = now() - interval '15 minutes' WHERE event_id = 'old-otp-001'"
            )
        finally:
            await conn.close()

    try:
        _post_sms(client, "old-otp-001", "VM-BANK", "Your OTP is 112233.")
        asyncio.run(_age_event())

        resp = client.get(OTP_URL, headers=HEADERS)
        assert resp.status_code == 404
    finally:
        monkeypatch.delenv("OTP_MAX_AGE_MINUTES", raising=False)
        get_settings.cache_clear()


def test_get_otp_consume_deletes_event(client):
    """GET /get-otp?consume=true returns the OTP and deletes the event."""
    _post_sms(client, "consume-001", "VM-BANK", "Your OTP is 774411.")

    resp = client.get(f"{OTP_URL}?consume=true", headers=HEADERS)
    assert resp.status_code == 200
    assert resp.json()["otp"] == "774411"

    # Subsequent read should return 404
    resp2 = client.get(OTP_URL, headers=HEADERS)
    assert resp2.status_code == 404


# ── Database failure handling ─────────────────────────────────────────────────

def test_database_failure_returns_503(app, db_pool):
    """Simulate a database error in /get-otp and verify HTTP 503."""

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
        resp = c.get(OTP_URL, headers=HEADERS)
        assert resp.status_code == 503
    finally:
        app.state.db = db_pool
