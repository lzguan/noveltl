from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from ner.config import ner_settings


def create_engine_and_sessionmaker(
    db_url: str | None = None,
) -> tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(db_url or ner_settings.NER_DB_URL)
    session_factory = async_sessionmaker(engine, autoflush=False, expire_on_commit=False)
    return engine, session_factory


async_engine, AsyncSessionLocal = create_engine_and_sessionmaker()


async def get_async_db() -> AsyncGenerator[AsyncSession]:
    async with AsyncSessionLocal() as db:
        yield db
