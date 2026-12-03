"""
routers/webhook.py — POST /webhook/message487

Receives events from the Message487 Android app, validates the payload,
and persists it to PostgreSQL.
"""

from __future__ import annotations

import json
import logging

import asyncpg
import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status

from message487.auth import require_api_key
from message487.config import get_settings
from message487.otp_parser import parse_otp
from message487.schemas import Message487Payload, WebhookResponse

logger = logging.getLogger(__name__)

router = APIRouter()


async def relay_event_to_downstream(
    target_url: str,
    payload: dict,
    event_id: str | None,
    api_key: str | None,
    timeout: float,
    custom_headers: dict[str, str] | None = None,
) -> None:
    """Relay an ingested event to a downstream service asynchronously without blocking the client."""
    headers = {"Content-Type": "application/json"}
    if event_id:
        headers["X-External-Id"] = event_id
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    if custom_headers:
        headers.update(custom_headers)

    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(target_url, json=payload, headers=headers)
            if resp.is_success:
                logger.debug("Successfully relayed event %s to %s", event_id, target_url)
            else:
                logger.warning(
                    "Relay returned non-2xx status %s from %s for event %s",
                    resp.status_code,
                    target_url,
                    event_id,
                )
    except Exception as exc:
        logger.warning("Failed to relay event %s to %s: %s", event_id, target_url, exc)

_INSERT_SQL = """
    INSERT INTO events
        (event_id, device_id, message_type, source, sender, payload)
    VALUES ($1, $2, $3, $4, $5, $6)
    ON CONFLICT ON CONSTRAINT idx_events_event_device_unique
        DO NOTHING
    RETURNING id
"""

# asyncpg needs the JSONB value as a string
_INSERT_SQL_PLAIN = """
    INSERT INTO events
        (event_id, device_id, message_type, source, sender, is_otp, payload)
    VALUES ($1, $2, $3, $4, $5, $6, $7::jsonb)
    ON CONFLICT (event_id, device_id)
        WHERE event_id IS NOT NULL AND device_id IS NOT NULL
    DO NOTHING
    RETURNING id
"""


@router.post(
    "/webhook",
    response_model=WebhookResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(require_api_key)],
    summary="Receive a Message487 event",
)
async def receive_message487_event(
    payload: Message487Payload,
    request: Request,
    background_tasks: BackgroundTasks,
) -> WebhookResponse:
    """
    Authenticate, validate, and store an incoming Message487 event.

    - Returns **200** with the assigned row ID after the transaction commits.
    - Returns **409** (silently mapped to 200) when an event with the same
      ``event_id`` + ``device_id`` already exists (idempotent retry).
    - Returns **422** for malformed or invalid payloads (FastAPI default).
    - Returns **503** on database failure.
    - Relays valid event to downstream service asynchronously if configured.
    """
    settings = get_settings()
    pool: asyncpg.Pool = request.app.state.db

    payload_dict = payload.original_dict()
    payload_json = json.dumps(payload_dict)
    is_otp = bool(
        (payload.text and parse_otp(payload.text))
        or (payload.title and parse_otp(payload.title))
    )

    try:
        async with pool.acquire() as conn:
            async with conn.transaction():
                row = await conn.fetchrow(
                    _INSERT_SQL_PLAIN,
                    payload.event_id,
                    payload.device_id,
                    payload.normalised_message_type(),
                    payload.source,
                    payload.sender,
                    is_otp,
                    payload_json,
                )
    except asyncpg.PostgresError as exc:
        # Log without sensitive message content
        logger.error(
            "Database error storing message487 event: %s",
            type(exc).__name__,
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database error; please retry",
        ) from exc

    # Enqueue background relay to downstream service if configured
    if settings.relay_url:
        source_type = payload.normalised_message_type()
        target_url = settings.relay_url.format(source=source_type)
        background_tasks.add_task(
            relay_event_to_downstream,
            target_url=target_url,
            payload=payload_dict,
            event_id=payload.event_id,
            api_key=settings.relay_api_key,
            timeout=settings.relay_timeout,
            custom_headers=settings.relay_headers,
        )

    if row is None:
        # Duplicate event — treat as success (idempotent)
        logger.debug("Duplicate event_id/device_id pair; skipping insert")
        # We need to return an id; look up the existing row
        try:
            async with pool.acquire() as conn:
                existing = await conn.fetchrow(
                    """
                    SELECT id FROM events
                    WHERE event_id = $1 AND device_id = $2
                    LIMIT 1
                    """,
                    payload.event_id,
                    payload.device_id,
                )
            existing_id = existing["id"] if existing else 0
        except asyncpg.PostgresError:
            existing_id = 0

        return WebhookResponse(status="duplicate", id=existing_id)

    return WebhookResponse(id=row["id"])
