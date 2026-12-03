"""
database.py — asyncpg connection pool lifecycle management.
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import asyncpg
from alembic import command
from alembic.config import Config as AlembicConfig
from fastapi import FastAPI

logger = logging.getLogger(__name__)

_ALEMBIC_INI = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "alembic.ini")
)


def run_migrations(dsn: str) -> None:
    """Run Alembic migrations up to head synchronously (safe to call via to_thread)."""
    cfg = AlembicConfig(_ALEMBIC_INI)
    cfg.attributes["configure_logger"] = False
    cfg.attributes["database_url"] = dsn
    command.upgrade(cfg, "head")


async def create_pool(dsn: str, **kwargs) -> asyncpg.Pool:
    """Create and return an asyncpg connection pool."""
    return await asyncpg.create_pool(dsn, **kwargs)


async def cleanup_events(
    pool: asyncpg.Pool,
    otp_auto_delete_minutes: int,
    events_retention_days: int,
) -> None:
    """Delete expired OTP events and events older than the retention period."""
    async with pool.acquire() as conn:
        if otp_auto_delete_minutes > 0:
            await conn.execute(
                "DELETE FROM events WHERE is_otp = true AND received_at < now() - make_interval(mins => $1)",
                otp_auto_delete_minutes,
            )
        if events_retention_days > 0:
            await conn.execute(
                "DELETE FROM events WHERE received_at < now() - make_interval(days => $1)",
                events_retention_days,
            )


async def _cleanup_loop(
    pool: asyncpg.Pool,
    otp_auto_delete_minutes: int,
    events_retention_days: int,
    interval_seconds: int = 60,
) -> None:
    while True:
        try:
            await cleanup_events(pool, otp_auto_delete_minutes, events_retention_days)
        except Exception as exc:
            logger.warning("Event cleanup failed: %s", type(exc).__name__)
        await asyncio.sleep(interval_seconds)


def make_db_lifespan(
    dsn: str,
    otp_auto_delete_minutes: int = 0,
    events_retention_days: int = 365,
):
    """
    Create a FastAPI lifespan context manager that runs Alembic migrations on
    startup, attaches an asyncpg pool to app.state.db, runs periodic cleanup,
    and closes everything on shutdown.
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        logger.info("Running Alembic migrations...")
        await asyncio.to_thread(run_migrations, dsn)
        app.state.db = await create_pool(dsn, min_size=2, max_size=10)
        cleanup_task: asyncio.Task[None] | None = None
        if otp_auto_delete_minutes > 0 or events_retention_days > 0:
            cleanup_task = asyncio.create_task(
                _cleanup_loop(app.state.db, otp_auto_delete_minutes, events_retention_days)
            )
        try:
            yield
        finally:
            if cleanup_task is not None:
                cleanup_task.cancel()
                try:
                    await cleanup_task
                except asyncio.CancelledError:
                    pass
            await app.state.db.close()

    return lifespan