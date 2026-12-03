"""
middleware.py — Request body size limiting middleware.

FastAPI / Starlette do not enforce a body size limit by default.
This middleware reads the Content-Length header and the actual body,
rejecting oversized requests before they reach route handlers.
"""

from __future__ import annotations

import logging

from fastapi import Response, status
from starlette.types import ASGIApp, Receive, Scope, Send

logger = logging.getLogger(__name__)


class BodySizeLimitMiddleware:
    """Reject requests whose body exceeds *max_bytes*."""

    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # Fast-path: check Content-Length header first
        for header_name, header_val in scope.get("headers", []):
            if header_name.lower() == b"content-length":
                try:
                    if int(header_val) > self.max_bytes:
                        logger.warning(
                            "Request rejected: Content-Length %s exceeds limit %s",
                            header_val,
                            self.max_bytes,
                        )
                        response = Response(
                            content='{"detail":"Request body too large"}',
                            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                            media_type="application/json",
                        )
                        await response(scope, receive, send)
                        return
                except ValueError:
                    pass
                break

        # Streaming size check wrapping receive()
        total_bytes = 0

        async def limited_receive():
            nonlocal total_bytes
            message = await receive()
            if message["type"] == "http.request":
                body = message.get("body", b"")
                total_bytes += len(body)
                if total_bytes > self.max_bytes:
                    logger.warning(
                        "Request rejected: streamed body exceeded limit %s",
                        self.max_bytes,
                    )
                    raise _BodyTooLargeException()
            return message

        try:
            await self.app(scope, limited_receive, send)
        except _BodyTooLargeException:
            response = Response(
                content='{"detail":"Request body too large"}',
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                media_type="application/json",
            )
            await response(scope, receive, send)


class _BodyTooLargeException(Exception):
    pass
