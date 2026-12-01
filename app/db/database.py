from collections.abc import AsyncGenerator
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import AsyncAdaptedQueuePool

from app.core.config import settings


def _build_connect_args() -> dict[str, Any]:
    args: dict[str, Any] = {}
    if settings.DB_STATEMENT_CACHE_SIZE is not None:
        args["statement_cache_size"] = settings.DB_STATEMENT_CACHE_SIZE
    if settings.DB_SSL_MODE:
        args["ssl"] = settings.DB_SSL_MODE
    return args


engine = create_async_engine(
    settings.async_database_url,
    echo=False,
    future=True,
    pool_size=settings.DB_POOL_SIZE,
    max_overflow=settings.DB_MAX_OVERFLOW,
    pool_timeout=settings.DB_POOL_TIMEOUT,
    pool_recycle=settings.DB_POOL_RECYCLE,
    pool_pre_ping=True,
    connect_args=_build_connect_args(),
)


def get_db_pool_metrics() -> dict[str, int]:
    """Returns live SQLAlchemy connection-pool telemetry."""
    pool = engine.pool
    if isinstance(pool, AsyncAdaptedQueuePool):
        return {
            "pool_size": pool.size(),
            "checked_in": pool.checkedin(),
            "checked_out": pool.checkedout(),
            "overflow": pool.overflow(),
        }
    return {
        "pool_size": 0,
        "checked_in": 0,
        "checked_out": 0,
        "overflow": 0,
    }


AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


class Base(DeclarativeBase):
    pass


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        try:
            yield session
        except Exception as e:
            print(f"ORIGINAL ERROR IN ENDPOINT: {repr(e)}")
            raise
