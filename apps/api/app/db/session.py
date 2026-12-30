from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import settings


def async_database_url(database_url: str | URL) -> URL:
    parsed = make_url(database_url) if isinstance(database_url, str) else database_url
    if parsed.drivername in {"postgres", "postgresql"}:
        return parsed.set(drivername="postgresql+asyncpg")
    if parsed.drivername == "postgresql+asyncpg":
        return parsed
    raise ValueError("DATABASE_URL must use PostgreSQL with the asyncpg driver")


engine = create_async_engine(
    async_database_url(settings.database_url),
    pool_pre_ping=True,
    future=True,
)
AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
