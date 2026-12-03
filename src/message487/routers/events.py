"""
routers/events.py — GET /events and DELETE /events/{event_id}

Provides filtered event listing and event deletion by event_id.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from message487.auth import require_api_key
from message487.config import get_settings
from message487.schemas import HistoryEventResponse

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get(
    "/events",
    response_model=list[HistoryEventResponse],
    dependencies=[Depends(require_api_key)],
    summary="Retrieve recent stored events",
)
async def list_events(
    request: Request,
    count: int = Query(
        default=10,
        ge=1,
        le=200,
        description="Maximum number of recent events to return (1–200)",
    ),
    message_type: str | None = Query(default=None, description="Filter by message_type (e.g. sms, notification)"),
    source: str | None = Query(default=None, description="Filter by source"),
    sender: str | None = Query(default=None, description="Filter by sender"),
    since: datetime | None = Query(default=None, description="Return events with received_at >= since"),
) -> list[HistoryEventResponse]:
    """Retrieve the most recent stored events ordered by `received_at DESC`."""
    pool: asyncpg.Pool = request.app.state.db

    conditions: list[str] = []
    params: list[Any] = []

    if message_type is not None:
        params.append(message_type.lower())
        conditions.append(f"message_type = ${len(params)}")
    if source is not None:
        params.append(source)
        conditions.append(f"source = ${len(params)}")
    if sender is not None:
        params.append(sender)
        conditions.append(f"sender = ${len(params)}")
    if since is not None:
        params.append(since)
        conditions.append(f"received_at >= ${len(params)}")

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    params.append(count)
    query = f"""
        SELECT id, event_id, device_id, message_type, source, sender, received_at, payload
        FROM events
        {where_clause}
        ORDER BY received_at DESC
        LIMIT ${len(params)}
    """

    try:
        async with pool.acquire() as conn:
            rows = await conn.fetch(query, *params)
    except asyncpg.PostgresError as exc:
        logger.error("Database error in GET /events: %s", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database error; please retry",
        ) from exc

    tz = get_settings().tz
    results: list[HistoryEventResponse] = []
    for row in rows:
        payload_val = row["payload"]
        if isinstance(payload_val, str):
            try:
                payload_obj: dict[str, Any] = json.loads(payload_val)
            except Exception:
                payload_obj = {"raw": payload_val}
        elif isinstance(payload_val, dict):
            payload_obj = payload_val
        else:
            payload_obj = {}

        results.append(
            HistoryEventResponse(
                id=row["id"],
                event_id=row["event_id"],
                device_id=row["device_id"],
                message_type=row["message_type"],
                source=row["source"],
                sender=row["sender"],
                received_at=row["received_at"].astimezone(tz),
                payload=payload_obj,
            )
        )

    return results


@router.delete(
    "/events/{event_id}",
    dependencies=[Depends(require_api_key)],
    summary="Delete stored event(s) by event_id",
)
async def delete_event(event_id: str, request: Request) -> dict[str, Any]:
    """Delete stored event(s) matching `event_id`."""
    pool: asyncpg.Pool = request.app.state.db

    try:
        async with pool.acquire() as conn:
            deleted = await conn.fetch(
                "DELETE FROM events WHERE event_id = $1 RETURNING id",
                event_id,
            )
    except asyncpg.PostgresError as exc:
        logger.error("Database error in DELETE /events/%s: %s", event_id, type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database error; please retry",
        ) from exc

    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Event {event_id!r} not found",
        )

    return {"status": "deleted", "event_id": event_id, "deleted": len(deleted)}
