"""Async Postgres access via SQLAlchemy core (asyncpg driver).

We use a thin engine + raw SQL (text) rather than the ORM: the schema is small,
and explicit SQL keeps the idempotent upsert semantics obvious.
"""
from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from arbbot.common.config import get_settings

_engine: AsyncEngine | None = None


def _async_dsn(dsn: str) -> str:
    # SQLAlchemy needs the asyncpg driver prefix.
    if dsn.startswith("postgresql+asyncpg://"):
        return dsn
    if dsn.startswith("postgresql://"):
        return dsn.replace("postgresql://", "postgresql+asyncpg://", 1)
    if dsn.startswith("postgres://"):
        return dsn.replace("postgres://", "postgresql+asyncpg://", 1)
    return dsn


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        settings = get_settings()
        _engine = create_async_engine(
            _async_dsn(settings.pg_dsn), pool_size=10, max_overflow=20, future=True
        )
    return _engine


@asynccontextmanager
async def connection() -> AsyncIterator[AsyncConnection]:
    engine = get_engine()
    async with engine.begin() as conn:
        yield conn


async def healthcheck() -> bool:
    try:
        async with connection() as conn:
            await conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False
