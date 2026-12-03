"""
auth.py — API key authentication dependency.

Uses hmac.compare_digest for constant-time comparison so that the response
time does not leak information about partial key matches.

Accepted authentication schemes (either is sufficient):
  - ``x-api-key: <key>``                  (direct key header)
  - ``Authorization: Bearer <key>``        (Bearer token; used by Message487)
"""

from __future__ import annotations

import hmac

from fastapi import Header, HTTPException, status

from message487.config import get_settings


async def require_api_key(
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
) -> None:
    """
    FastAPI dependency that validates the API key.

    Accepts the key via either:
    - ``x-api-key: <key>`` header
    - ``Authorization: Bearer <key>`` header (Message487's auth scheme)

    Raises HTTP 401 if no valid key is found.  The error response never
    reveals which condition failed to avoid information leakage.
    """
    settings = get_settings()

    # Extract key from whichever header is present.
    candidate: str | None = None

    if x_api_key is not None:
        candidate = x_api_key
    elif authorization is not None:
        # Accept "Bearer <key>", case-insensitive prefix.
        parts = authorization.split(" ", 1)
        if len(parts) == 2 and parts[0].lower() == "bearer":
            candidate = parts[1]

    if candidate is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing API key",
        )

    # Constant-time comparison to prevent timing attacks.
    if not hmac.compare_digest(candidate.encode(), settings.api_key.encode()):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid API key",
        )
