"""
main.py — Application factory and entry point.
"""

from __future__ import annotations

import logging
import logging.config

from fastapi import FastAPI, HTTPException, Request, status

from message487.config import get_settings
from message487.database import make_db_lifespan
from message487.middleware import BodySizeLimitMiddleware
from message487.routers import events, otp, webhook

# ── Logging ───────────────────────────────────────────────────────────────────
# Configured before anything else. No sensitive fields are logged anywhere.
logging.config.dictConfig(
    {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {
            "default": {
                "format": "%(asctime)s %(levelname)-8s %(name)s: %(message)s",
                "datefmt": "%Y-%m-%dT%H:%M:%S",
            }
        },
        "handlers": {
            "console": {
                "class": "logging.StreamHandler",
                "formatter": "default",
            }
        },
        "root": {"level": "INFO", "handlers": ["console"]},
        # Suppress verbose asyncpg noise
        "loggers": {
            "asyncpg": {"level": "WARNING"},
        },
    }
)

logger = logging.getLogger(__name__)


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    settings = get_settings()

    app = FastAPI(
        title="Message487 Ingestion Service",
        description=(
            "Receives and stores Message487 webhook events and exposes "
            "the most recently received OTP for authorized retrieval."
        ),
        version="1.0.0",
        docs_url="/docs" if settings.is_dev else None,
        redoc_url="/redoc" if settings.is_dev else None,
        openapi_url="/openapi.json" if settings.is_dev else None,
        lifespan=make_db_lifespan(
            settings.database_url,
            otp_auto_delete_minutes=settings.otp_auto_delete_minutes,
            events_retention_days=settings.events_retention_days,
        ),
    )

    # ── Middleware ─────────────────────────────────────────────────────────────
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_body_size)

    # ── Routers ────────────────────────────────────────────────────────────────
    app.include_router(webhook.router)
    app.include_router(otp.router)
    app.include_router(events.router)

    @app.get("/health", include_in_schema=False)
    async def health() -> dict:
        return {"status": "ok"}

    @app.get("/health/ready", include_in_schema=False)
    async def health_ready(request: Request) -> dict:
        try:
            async with request.app.state.db.acquire() as conn:
                await conn.fetchval("SELECT 1")
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Database not ready",
            ) from exc
        return {"status": "ready"}

    logger.info(
        "Message487 ingestion service configured (host=%s port=%s)",
        settings.host,
        settings.port,
    )

    return app


app = create_app()

if __name__ == "__main__":
    import uvicorn

    s = get_settings()
    uvicorn.run(
        "message487.main:app",
        host=s.host,
        port=s.port,
        reload=False,
    )
