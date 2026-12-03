"""
tests/test_webhook.py — Tests for POST /webhook/message487

Covers:
- Valid SMS ingestion
- Valid Android notification ingestion
- Missing API key → 401
- Invalid API key → 401
- Malformed JSON → 422
- Missing required fields → 422
- Database persistence (row actually appears in DB)
- Duplicate event handling (idempotent re-delivery)
- Oversized request body → 413
"""

from __future__ import annotations

import asyncio
import json

import pytest

from tests.conftest import TEST_API_KEY, _run

WEBHOOK_URL = "/webhook"

VALID_SMS_PAYLOAD = {
    "schema_version": "1",
    "event_id": "evt-sms-001",
    "device_id": "dev-abc-123",
    "device_code": "my-phone",
    "message_type": "sms",
    "occurred_at": "2026-10-19T08:30:00+05:30",
    "source": "android",
    "source_name": "Android SMS",
    "text": "Your OTP is 482910. Valid for 5 minutes.",
    "sender": "ExampleBank",
}

VALID_NOTIFICATION_PAYLOAD = {
    "schema_version": "1",
    "event_id": "evt-notif-001",
    "device_id": "dev-abc-123",
    "device_code": "my-phone",
    "message_type": "notification",
    "occurred_at": "2026-10-19T09:00:00+05:30",
    "source": "com.whatsapp",
    "source_name": "WhatsApp",
    "text": "John: Hey, are you available?",
    "title": "John",
}


# ── Auth ───────────────────────────────────────────────────────────────────────

def test_missing_api_key_returns_401(client):
    resp = client.post(WEBHOOK_URL, json=VALID_SMS_PAYLOAD)
    assert resp.status_code == 401


def test_invalid_api_key_returns_401(client):
    resp = client.post(
        WEBHOOK_URL,
        json=VALID_SMS_PAYLOAD,
        headers={"x-api-key": "wrong-key"},
    )
    assert resp.status_code == 401


def test_bearer_auth_accepted(client):
    """Message487 sends Authorization: Bearer <key>; must be accepted."""
    resp = client.post(
        WEBHOOK_URL,
        json=VALID_SMS_PAYLOAD,
        headers={"Authorization": f"Bearer {TEST_API_KEY}"},
    )
    assert resp.status_code == 200


def test_invalid_bearer_returns_401(client):
    resp = client.post(
        WEBHOOK_URL,
        json=VALID_SMS_PAYLOAD,
        headers={"Authorization": "Bearer wrong-key"},
    )
    assert resp.status_code == 401


def test_malformed_authorization_header_returns_401(client):
    """Authorization header without 'Bearer ' prefix should be rejected."""
    resp = client.post(
        WEBHOOK_URL,
        json=VALID_SMS_PAYLOAD,
        headers={"Authorization": TEST_API_KEY},  # no "Bearer " prefix
    )
    assert resp.status_code == 401


# ── Valid ingestion ────────────────────────────────────────────────────────────

def test_valid_sms_ingestion(client):
    resp = client.post(
        WEBHOOK_URL,
        json=VALID_SMS_PAYLOAD,
        headers={"x-api-key": TEST_API_KEY},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] in ("received", "duplicate")
    assert isinstance(body["id"], int)


def test_valid_notification_ingestion(client):
    resp = client.post(
        WEBHOOK_URL,
        json=VALID_NOTIFICATION_PAYLOAD,
        headers={"x-api-key": TEST_API_KEY},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] in ("received", "duplicate")
    assert isinstance(body["id"], int)


# ── Validation ────────────────────────────────────────────────────────────────

def test_malformed_json_returns_422(client):
    resp = client.post(
        WEBHOOK_URL,
        content=b"not valid json{{{",
        headers={"x-api-key": TEST_API_KEY, "content-type": "application/json"},
    )
    assert resp.status_code == 422


def test_missing_required_field_returns_422(client):
    # message_type and source are required
    payload = {**VALID_SMS_PAYLOAD}
    del payload["message_type"]
    resp = client.post(
        WEBHOOK_URL,
        json=payload,
        headers={"x-api-key": TEST_API_KEY},
    )
    assert resp.status_code == 422


# ── Database persistence ───────────────────────────────────────────────────────

def test_event_persisted_in_database(client, db_pool):
    unique_payload = {**VALID_SMS_PAYLOAD, "event_id": "evt-persist-test"}
    resp = client.post(
        WEBHOOK_URL,
        json=unique_payload,
        headers={"x-api-key": TEST_API_KEY},
    )
    assert resp.status_code == 200
    row_id = resp.json()["id"]

    async def _check():
        async with db_pool.acquire() as conn:
            return await conn.fetchrow(
                "SELECT * FROM events WHERE id = $1", row_id
            )

    row = _run(_check())
    assert row is not None
    assert row["message_type"] == "sms"
    assert row["sender"] == "ExampleBank"
    payload_stored = json.loads(row["payload"])
    assert payload_stored["event_id"] == "evt-persist-test"


# ── Duplicate handling ────────────────────────────────────────────────────────

def test_duplicate_event_is_accepted_without_error(client):
    """
    Message487 may retry delivery. Sending the same event_id+device_id
    twice must not raise an error.
    """
    payload = {**VALID_SMS_PAYLOAD, "event_id": "evt-dup-test"}
    headers = {"x-api-key": TEST_API_KEY}

    resp1 = client.post(WEBHOOK_URL, json=payload, headers=headers)
    resp2 = client.post(WEBHOOK_URL, json=payload, headers=headers)

    assert resp1.status_code == 200
    assert resp2.status_code == 200
    assert resp1.json()["status"] == "received"
    assert resp2.json()["status"] == "duplicate"


def test_same_event_id_different_device_stored_separately(client, db_pool):
    shared_event_id = "evt-shared-001"
    payload_a = {**VALID_SMS_PAYLOAD, "event_id": shared_event_id, "device_id": "dev-A"}
    payload_b = {**VALID_SMS_PAYLOAD, "event_id": shared_event_id, "device_id": "dev-B"}
    headers = {"x-api-key": TEST_API_KEY}

    resp_a = client.post(WEBHOOK_URL, json=payload_a, headers=headers)
    resp_b = client.post(WEBHOOK_URL, json=payload_b, headers=headers)

    assert resp_a.status_code == 200
    assert resp_b.status_code == 200
    assert resp_a.json()["status"] == "received"
    assert resp_b.json()["status"] == "received"

    async def _count():
        async with db_pool.acquire() as conn:
            return await conn.fetchval(
                "SELECT COUNT(*) FROM events WHERE event_id = $1",
                shared_event_id,
            )

    count = _run(_count())
    assert count == 2


# ── Body size limit ────────────────────────────────────────────────────────────

def test_oversized_body_returns_413(client):
    large_payload = {"message_type": "sms", "source": "android", "text": "x" * 70_000}
    resp = client.post(
        WEBHOOK_URL,
        content=json.dumps(large_payload).encode(),
        headers={"x-api-key": TEST_API_KEY, "content-type": "application/json"},
    )
    assert resp.status_code == 413

def test_webhook_relays_to_downstream(client, monkeypatch):
    from unittest.mock import AsyncMock, patch
    from message487.config import get_settings

    mock_relay = AsyncMock()
    with patch("message487.routers.webhook.relay_event_to_downstream", mock_relay):
        # Override settings relay_url
        settings = get_settings()
        monkeypatch.setattr(settings, "relay_url", "http://test-server/api/v1/webhooks/{source}")
        monkeypatch.setattr(settings, "relay_api_key", "test-secret")
        monkeypatch.setattr(settings, "relay_headers", {"X-Custom-Header": "custom-val"})

        payload = {**VALID_SMS_PAYLOAD, "event_id": "evt-relay-001"}
        resp = client.post(
            WEBHOOK_URL,
            json=payload,
            headers={"x-api-key": TEST_API_KEY},
        )
        assert resp.status_code == 200
        mock_relay.assert_called_once()
        args, kwargs = mock_relay.call_args
        assert kwargs["target_url"] == "http://test-server/api/v1/webhooks/sms"
        assert kwargs["event_id"] == "evt-relay-001"
        assert kwargs["api_key"] == "test-secret"
        assert kwargs["custom_headers"] == {"X-Custom-Header": "custom-val"}
        assert kwargs["payload"]["event_id"] == "evt-relay-001"
        assert kwargs["payload"]["sender"] == "ExampleBank"


async def test_relay_event_to_downstream_sends_custom_headers():
    from unittest.mock import AsyncMock, MagicMock, patch
    from message487.routers.webhook import relay_event_to_downstream

    mock_response = MagicMock(is_success=True, status_code=200)
    mock_http_client = AsyncMock()
    mock_http_client.post = AsyncMock(return_value=mock_response)
    mock_http_client.__aenter__ = AsyncMock(return_value=mock_http_client)
    mock_http_client.__aexit__ = AsyncMock(return_value=None)

    with patch("message487.routers.webhook.httpx.AsyncClient", return_value=mock_http_client):
        await relay_event_to_downstream(
            target_url="http://test-server/hook",
            payload={"text": "hi"},
            event_id="evt-123",
            api_key="bearer-secret",
            timeout=3.0,
            custom_headers={"X-API-Key": "custom-key", "X-Env": "prod"},
        )

    mock_http_client.post.assert_awaited_once_with(
        "http://test-server/hook",
        json={"text": "hi"},
        headers={
            "Content-Type": "application/json",
            "X-External-Id": "evt-123",
            "Authorization": "Bearer bearer-secret",
            "X-API-Key": "custom-key",
            "X-Env": "prod",
        },
    )

