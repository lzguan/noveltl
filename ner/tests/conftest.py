import os
from collections.abc import AsyncGenerator, Callable, Generator
from pathlib import Path

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from alembic import command
from ner.main import create_app
from ner.models import Base

NER_ROOT = Path(__file__).resolve().parent.parent
FALLBACK_TEST_DB_NAME = "ner_test"


def _resolve_ner_test_url() -> str:
    explicit = os.getenv("NER_TEST_DB_URL", "").strip()
    if explicit:
        return explicit

    editor_test_url = os.getenv("EDITOR_TEST_DB_URL", "").strip()
    if not editor_test_url:
        raise OSError("Neither NER_TEST_DB_URL nor EDITOR_TEST_DB_URL is set for ner tests.")

    parsed = make_url(editor_test_url)
    admin_engine = create_engine(editor_test_url, isolation_level="AUTOCOMMIT")
    try:
        with admin_engine.connect() as conn:
            exists = conn.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :name"),
                {"name": FALLBACK_TEST_DB_NAME},
            ).scalar_one_or_none()
            if exists is None:
                conn.execute(text(f'CREATE DATABASE "{FALLBACK_TEST_DB_NAME}"'))
    finally:
        admin_engine.dispose()

    return parsed.set(database=FALLBACK_TEST_DB_NAME).render_as_string(hide_password=False)


@pytest.fixture(scope="session")
def ner_test_url() -> str:
    return _resolve_ner_test_url()


@pytest.fixture(scope="session")
def database_schema(ner_test_url: str) -> Generator[None]:
    engine = create_engine(ner_test_url)
    try:
        with engine.connect() as conn:
            conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
            conn.commit()

        alembic_cfg = Config(str(NER_ROOT / "alembic.ini"))
        alembic_cfg.set_main_option("script_location", str(NER_ROOT / "alembic"))
        alembic_cfg.set_main_option("sqlalchemy.url", ner_test_url)
        command.upgrade(alembic_cfg, "head")
        command.check(alembic_cfg)
        yield
    finally:
        engine.dispose()


@pytest.fixture
def sync_engine(ner_test_url: str) -> Generator[Engine]:
    engine = create_engine(ner_test_url)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def async_engine_fixture(ner_test_url: str) -> Generator[AsyncEngine]:
    engine = create_async_engine(ner_test_url, poolclass=NullPool)
    try:
        yield engine
    finally:
        engine.sync_engine.dispose()


@pytest.fixture
def async_session_factory(
    database_schema: None,
    sync_engine: Engine,
    async_engine_fixture: AsyncEngine,
) -> async_sessionmaker[AsyncSession]:
    with sync_engine.begin() as conn:
        tables = ", ".join(
            conn.dialect.identifier_preparer.format_table(table) for table in Base.metadata.sorted_tables
        )
        conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    return async_sessionmaker(async_engine_fixture, autoflush=False, expire_on_commit=False)


@pytest.fixture
async def db_session(
    async_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncGenerator[AsyncSession]:
    async with async_session_factory() as session:
        yield session


@pytest.fixture
def make_client(
    async_session_factory: async_sessionmaker[AsyncSession],
) -> Callable[..., TestClient]:
    def _factory(*, api_key: str = "", upload_chunk_timeout: float = 30.0) -> TestClient:
        app = create_app(
            session_factory=async_session_factory,
            api_key=api_key,
            upload_chunk_timeout=upload_chunk_timeout,
        )
        return TestClient(app)

    return _factory
