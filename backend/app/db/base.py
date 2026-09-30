from __future__ import annotations

from sqlalchemy import inspect
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.config import get_settings


class Base(DeclarativeBase):
    pass


_engine = create_async_engine(get_settings().database_url)
session_factory = async_sessionmaker(_engine, expire_on_commit=False, class_=AsyncSession)


async def get_session() -> AsyncSession:
    async with session_factory() as session:
        yield session


async def ensure_schema_ready() -> None:
    """Fail loudly at startup if migrations haven't been applied, instead of
    silently creating tables (which would drift from what Alembic thinks the
    schema is). Schema changes go through ``alembic revision --autogenerate``
    + ``alembic upgrade head`` now — see backend/alembic/README.
    """
    async with _engine.connect() as conn:
        table_names = await conn.run_sync(lambda sync_conn: inspect(sync_conn).get_table_names())
    expected = set(Base.metadata.tables)
    missing = expected - set(table_names)
    if missing:
        raise RuntimeError(
            f"database is missing tables {sorted(missing)} — run `alembic upgrade head` "
            "in backend/ before starting the server"
        )
