"""
routers/otp.py — GET /get-otp

Returns the most recently stored OTP extracted from stored events (SMS, notifications, etc.).
"""

from __future__ import annotations

import logging

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from message487.auth import require_api_key
from message487.config import get_settings
from message487.otp_parser import parse_otp
from message487.schemas import OtpResponse

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get(
    "/get-otp",
    response_model=OtpResponse,
    dependencies=[Depends(require_api_key)],
    summary="Retrieve the most recent OTP from stored events",
)
async def get_latest_otp(
    request: Request,
    consume: bool = Query(default=False, description="Delete the OTP event after reading"),
) -> OtpResponse:
    """
    Search stored events for the most recent OTP irrespective of source/message_type.

    - Extracts OTP using the ClearSMS-ported parser (`parse_otp`) from `text` or `title`.
    - Optionally deletes the matched event when `consume=true`.
    - Returns **404** when no matching OTP is found.
    - The OTP value itself is never written to application logs.
    """
    pool: asyncpg.Pool = request.app.state.db
    settings = get_settings()
    tz = settings.tz

    # Retrieve a batch of recent events to account for non-OTP messages.
    _BATCH_SIZE = 50
    if settings.otp_max_age_minutes > 0:
        query = """
            SELECT id, sender, received_at, payload->>'text' AS text, payload->>'title' AS title
            FROM events
            WHERE received_at >= now() - make_interval(mins => $1)
            ORDER BY received_at DESC
            LIMIT $2
        """
        params: list[int] = [settings.otp_max_age_minutes, _BATCH_SIZE]
    else:
        query = """
            SELECT id, sender, received_at, payload->>'text' AS text, payload->>'title' AS title
            FROM events
            ORDER BY received_at DESC
            LIMIT $1
        """
        params = [_BATCH_SIZE]

    try:
        async with pool.acquire() as conn:
            rows = await conn.fetch(query, *params)
            for row in rows:
                otp: str | None = None
                for field in (row["text"], row["title"]):
                    if field:
                        otp = parse_otp(field)
                        if otp is not None:
                            break

                if otp is not None:
                    if consume:
                        await conn.execute("DELETE FROM events WHERE id = $1", row["id"])
                    # Do NOT log the OTP value.
                    logger.debug("OTP found in event (value redacted)")
                    return OtpResponse(
                        otp=otp,
                        sender=row["sender"],
                        received_at=row["received_at"].astimezone(tz),
                    )
    except asyncpg.PostgresError as exc:
        logger.error("Database error in /get-otp: %s", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database error; please retry",
        ) from exc

    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="No OTP found in recent events",
    )
