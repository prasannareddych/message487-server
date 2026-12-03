import asyncio
import os
import re
from logging.config import fileConfig
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

from dotenv import load_dotenv
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from alembic import context

load_dotenv()

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Interpret the config file for Python logging.
# This line sets up loggers basically.
if config.config_file_name is not None and config.attributes.get("configure_logger", True):
    fileConfig(config.config_file_name, disable_existing_loggers=False)

# add your model's MetaData object here
# for 'autogenerate' support
# from myapp import mymodel
# target_metadata = mymodel.Base.metadata
target_metadata = None


def _resolve_db_config() -> tuple[str, str | None]:
    """
    Resolve DATABASE_URL for SQLAlchemy asyncpg, extracting any `search_path`
    from `?options=-c search_path=...` because SQLAlchemy forwards query params
    as kwargs to `asyncpg.connect()`, which rejects `options`.
    """
    url = (
        config.attributes.get("database_url")
        or os.environ.get("DATABASE_URL")
        or config.get_main_option("sqlalchemy.url")
        or ""
    )
    if url.startswith("postgres://"):
        url = "postgresql+asyncpg://" + url[len("postgres://"):]
    elif url.startswith("postgresql://"):
        url = "postgresql+asyncpg://" + url[len("postgresql://"):]

    parsed = urlparse(url)
    query = parse_qs(parsed.query, keep_blank_values=True)
    schema: str | None = None

    if "options" in query:
        for opt in query.pop("options"):
            match = re.search(r"-c\s*search_path=([^\s,]+)", opt)
            if match:
                schema = match.group(1)
        clean_query = urlencode(query, doseq=True)
        url = urlunparse(parsed._replace(query=clean_query))

    return url, schema


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    url, schema = _resolve_db_config()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        version_table_schema=schema,
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection, schema: str | None = None) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        version_table_schema=schema,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Create an async Engine and run migrations."""
    url, schema = _resolve_db_config()
    section = config.get_section(config.config_ini_section, {})
    section["sqlalchemy.url"] = url

    connect_args = {"server_settings": {"search_path": schema}} if schema else {}
    connectable = async_engine_from_config(
        section,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args=connect_args,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations, schema)

    await connectable.dispose()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
