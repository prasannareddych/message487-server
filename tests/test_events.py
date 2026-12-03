"""
tests/test_events.py — Tests for GET /events, DELETE /events/{event_id}, and cleanup.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import asyncpg

from message487.database import cleanup_events
from tests.conftest import TEST_API_KEY, TEST_DB_URL

EVENTS_URL = "/events"
WEBHOOK_URL = "/webhook"
HEADERS = {"x-api-key": TEST_API_KEY}


def _post_event(
    client,
    event_id: str,
    *,
    message_type: str = "sms",
    source: str = "android",
    sender: str | None = "BankAlert",
    text: str = "Test message",
):
    payload = {
        "schema_version": "1",
        "event_id": event_id,
        "device_id": "dev-events-tests",
        "device_code": "test-phone",
        "message_type": message_type,
        "occurred_at": "2026-10-19T10:00:00+05:30",
        "source": source,
        "source_name": "Android",
        "text": text,
    }
    if sender is not None:
        payload["sender"] = sender
    return client.post(WEBHOOK_URL, json=payload, headers=HEADERS)


def test_events_missing_key_returns_401(client):
    resp = client.get(EVENTS_URL)
    assert resp.status_code == 401


def test_events_invalid_key_returns_401(client):
    resp = client.get(EVENTS_URL, headers={"x-api-key": "bad-key"})
    assert resp.status_code == 401


def test_events_bearer_auth_accepted(client):
    _post_event(client, "evt-bearer", text="Bearer test")
    resp = client.get(EVENTS_URL, headers={"Authorization": f"Bearer {TEST_API_KEY}"})
    assert resp.status_code == 200
    events = resp.json()
    assert len(events) >= 1
    assert events[0]["event_id"] == "evt-bearer"


def test_events_default_count_is_10(client):
    for i in range(15):
        resp = _post_event(client, f"evt-default-{i}", text=f"Message {i}")
        assert resp.status_code == 200

    resp = client.get(EVENTS_URL, headers=HEADERS)
    assert resp.status_code == 200
    events = resp.json()
    assert len(events) == 10
    assert events[0]["event_id"] == "evt-default-14"
    assert events[9]["event_id"] == "evt-default-5"


def test_events_custom_count(client):
    for i in range(5):
        _post_event(client, f"evt-custom-{i}", text=f"Message {i}")

    resp = client.get(f"{EVENTS_URL}?count=3", headers=HEADERS)
    assert resp.status_code == 200
    events = resp.json()
    assert len(events) == 3
    assert [e["event_id"] for e in events] == ["evt-custom-4", "evt-custom-3", "evt-custom-2"]


def test_events_empty_db_returns_empty_list(client):
    resp = client.get(EVENTS_URL, headers=HEADERS)
    assert resp.status_code == 200
    assert resp.json() == []


def test_events_invalid_count_returns_422(client):
    assert client.get(f"{EVENTS_URL}?count=0", headers=HEADERS).status_code == 422
    assert client.get(f"{EVENTS_URL}?count=abc", headers=HEADERS).status_code == 422


def test_events_filters(client):
    _post_event(client, "evt-sms-bank", message_type="sms", source="android", sender="HDFC")
    _post_event(
        client,
        "evt-notif-wa",
        message_type="notification",
        source="com.whatsapp",
        sender=None,
        text="Hi",
    )

    r1 = client.get(f"{EVENTS_URL}?message_type=notification", headers=HEADERS)
    assert r1.status_code == 200
    assert [e["event_id"] for e in r1.json()] == ["evt-notif-wa"]

    r2 = client.get(f"{EVENTS_URL}?source=com.whatsapp", headers=HEADERS)
    assert r2.status_code == 200
    assert [e["event_id"] for e in r2.json()] == ["evt-notif-wa"]

    r3 = client.get(f"{EVENTS_URL}?sender=HDFC", headers=HEADERS)
    assert r3.status_code == 200
    assert [e["event_id"] for e in r3.json()] == ["evt-sms-bank"]

    future = (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat()
    r4 = client.get(EVENTS_URL, params={"since": future}, headers=HEADERS)
    assert r4.status_code == 200
    assert r4.json() == []


def test_delete_event_by_event_id(client):
    _post_event(client, "evt-del-001", text="Delete me")
    resp = client.delete(f"{EVENTS_URL}/evt-del-001", headers=HEADERS)
    assert resp.status_code == 200
    assert resp.json() == {"status": "deleted", "event_id": "evt-del-001", "deleted": 1}

    # Deleting again yields 404
    resp2 = client.delete(f"{EVENTS_URL}/evt-del-001", headers=HEADERS)
    assert resp2.status_code == 404


def test_events_database_failure_returns_503(app, db_pool):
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
        resp = c.get(EVENTS_URL, headers=HEADERS)
        assert resp.status_code == 503
        assert "Database error" in resp.json()["detail"]
    finally:
        app.state.db = db_pool


def test_cleanup_events_auto_deletes_otps_and_expired_events(client):
    _post_event(client, "evt-otp-old", text="Your OTP is 482910")
    _post_event(client, "evt-normal-old", text="Package delivered")
    _post_event(client, "evt-very-old", text="Old log")

    async def _run_cleanup():
        pool = await asyncpg.create_pool(TEST_DB_URL, min_size=1, max_size=2)
        try:
            async with pool.acquire() as conn:
                await conn.execute(
                    "UPDATE events SET received_at = now() - interval '20 minutes' WHERE event_id IN ('evt-otp-old', 'evt-normal-old')"
                )
                await conn.execute(
                    "UPDATE events SET received_at = now() - interval '400 days' WHERE event_id = 'evt-very-old'"
                )
            await cleanup_events(pool, otp_auto_delete_minutes=15, events_retention_days=365)
        finally:
            await pool.close()

    asyncio.run(_run_cleanup())

    resp = client.get(EVENTS_URL, headers=HEADERS)
    assert resp.status_code == 200
    ids = [e["event_id"] for e in resp.json()]
    assert ids == ["evt-normal-old"]
