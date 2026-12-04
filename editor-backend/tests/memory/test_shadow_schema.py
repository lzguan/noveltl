from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import Connection, Engine, delete, func, insert, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.schema import CreateSchema, DropSchema

from src.languages.models import Language
from src.memory.models import Memory, MemoryChapterTask, MemoryGroup, MemoryJob
from src.memory.plugins.conventions.models import TranslationConvention
from src.memory.plugins.glossary.models import GlossaryAssociation, GlossaryTerm
from src.memory.plugins.translations.models import TermTranslation
from src.memory.shadow_models import (
    MemoryWorkspace,
    ShadowConvention,
    ShadowGlossaryAssociation,
    ShadowMemory,
    ShadowTerm,
    ShadowTermTranslation,
)
from src.memory.types import Creator, MemoryType
from src.models import Base
from src.novels.constants import NovelType, Visibility
from src.novels.models import Chapter, ChapterContent, Novel, SourceWork

SHADOW_MODELS = (ShadowMemory, ShadowTerm, ShadowGlossaryAssociation, ShadowTermTranslation, ShadowConvention)
NEW_TABLES = {MemoryWorkspace.__tablename__, *(model.__tablename__ for model in SHADOW_MODELS)}
type ShadowModel = ShadowMemory | ShadowTerm | ShadowGlossaryAssociation | ShadowTermTranslation | ShadowConvention

BACKEND_ROOT = Path(__file__).resolve().parents[2]


@dataclass
class ShadowSchema:
    connection: Connection
    job_id: UUID
    chapter_id: UUID
    group_id: UUID
    content_id: UUID
    schema_name: str


def _upgrade_head_in_connection(connection: Connection) -> None:
    alembic_cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    script = ScriptDirectory.from_config(alembic_cfg)
    revisions = list(reversed(list(script.walk_revisions("base", "head"))))
    with Operations.context(MigrationContext.configure(connection)):
        for rev in revisions:
            assert rev.module is not None
            rev.module.upgrade()


@pytest.fixture(scope="module")
def _module_shadow_schema(test_engine: Engine) -> Iterator[ShadowSchema]:
    with test_engine.begin() as connection:
        schema = "memory_shadow_test_" + uuid4().hex
        connection.execute(CreateSchema(schema))
        connection.execute(select(func.set_config("search_path", schema + ",public", True)))
        _upgrade_head_in_connection(connection)

        now = datetime.now(UTC)
        source_work_id = uuid4()
        novel_id = uuid4()
        chapter_id = uuid4()
        content_id = uuid4()
        group_id = uuid4()
        job_id = uuid4()

        connection.execute(
            insert(Language).values(language_code="en", language_name="English", created_at=now, updated_at=now)
        )
        connection.execute(
            insert(SourceWork).values(
                source_work_id=source_work_id, source_work_title="Test Source", created_at=now, updated_at=now
            )
        )
        connection.execute(
            insert(Novel).values(
                novel_id=novel_id,
                novel_title="Test Novel",
                novel_visibility=Visibility.PRIVATE,
                novel_type=NovelType.ORIGINAL,
                source_work_id=source_work_id,
                language_code="en",
                created_at=now,
                updated_at=now,
            )
        )
        connection.execute(
            insert(Chapter).values(
                chapter_id=chapter_id,
                novel_id=novel_id,
                chapter_num=1,
                chapter_title="Ch 1",
                chapter_is_public=False,
                created_at=now,
                updated_at=now,
            )
        )
        connection.execute(
            insert(ChapterContent).values(
                chapter_content_id=content_id,
                chapter_id=chapter_id,
                chapter_content_text="Hello world.",
                chapter_content_version=1,
                created_at=now,
                updated_at=now,
            )
        )
        connection.execute(
            insert(MemoryGroup).values(
                memory_group_id=group_id,
                novel_id=novel_id,
                memory_group_name="Default",
                memory_language="en",
                created_at=now,
                updated_at=now,
            )
        )
        connection.execute(
            insert(MemoryJob).values(
                memory_job_id=job_id,
                memory_group_id=group_id,
                job_params={},
                created_at=now,
                updated_at=now,
            )
        )
        connection.execute(
            insert(MemoryChapterTask).values(
                memory_job_id=job_id,
                chapter_id=chapter_id,
                stage_num=0,
                created_at=now,
                updated_at=now,
            )
        )
        # Published memory/term tables stay empty: staged identities must be usable
        # before publishing their parents.
        yield ShadowSchema(connection, job_id, chapter_id, group_id, content_id, schema)
        connection.execute(DropSchema(schema, cascade=True))


@pytest.fixture
def shadow_schema(_module_shadow_schema: ShadowSchema) -> Iterator[ShadowSchema]:
    savepoint = _module_shadow_schema.connection.begin_nested()
    try:
        yield _module_shadow_schema
    finally:
        if savepoint.is_active:
            savepoint.rollback()


def _workspace(data: ShadowSchema) -> UUID:
    workspace_id = uuid4()
    data.connection.execute(
        insert(MemoryWorkspace).values(
            workspace_id=workspace_id,
            memory_job_id=data.job_id,
            chapter_id=data.chapter_id,
            stage_num=0,
        )
    )
    return workspace_id


def _payloads(data: ShadowSchema) -> list[tuple[type[ShadowModel], dict[str, Any]]]:
    memory_id, term_id = uuid4(), uuid4()
    return [
        (
            ShadowMemory,
            {
                "memory_id": memory_id,
                "memory_group_id": data.group_id,
                "memory_type": MemoryType.FACT,
                "memory_observed_in": data.content_id,
                "memory_start_num": 1,
                "memory_content": "Example fact.",
                "creator_type": Creator.AGENT,
                "plugin_name": "glossary",
            },
        ),
        (ShadowTerm, {"term_id": term_id, "memory_group_id": data.group_id, "term": "Example"}),
        (ShadowGlossaryAssociation, {"term_id": term_id, "memory_id": memory_id}),
        (ShadowTermTranslation, {"term_id": term_id, "translation": "Example", "creator_type": Creator.AGENT}),
        (
            ShadowConvention,
            {
                "convention_id": uuid4(),
                "memory_group_id": data.group_id,
                "category": "naming",
                "title": "Example policy",
                "rule": "Preserve source name forms.",
                "creator_type": Creator.AGENT,
            },
        ),
    ]


def test_shadow_payload_columns_preserve_published_row_types():
    for published, shadow in [
        (Memory, ShadowMemory),
        (GlossaryTerm, ShadowTerm),
        (GlossaryAssociation, ShadowGlossaryAssociation),
        (TermTranslation, ShadowTermTranslation),
        (TranslationConvention, ShadowConvention),
    ]:
        for column in published.__table__.columns:
            staged = shadow.__table__.columns[column.name]
            assert str(column.type) == str(staged.type)
            assert column.nullable == staged.nullable
            assert getattr(column.type, "enums", None) == getattr(staged.type, "enums", None)


def test_migration_matches_registered_shadow_models(shadow_schema: ShadowSchema):
    def include_object(obj, _name, kind, _reflected, _compare_to):
        return obj.name in NEW_TABLES if kind == "table" else obj.table.name in NEW_TABLES

    context = MigrationContext.configure(
        shadow_schema.connection,
        opts={
            "include_object": include_object,
            "compare_server_default": True,
        },
    )
    assert compare_metadata(context, Base.metadata) == []


def test_drafts_with_unpublished_ids_are_isolated_and_cascade_with_their_workspace(shadow_schema: ShadowSchema):
    data = shadow_schema
    first, second = _workspace(data), _workspace(data)
    for model, payload in _payloads(data):
        for workspace_id in (first, second):
            data.connection.execute(insert(model).values(workspace_id=workspace_id, **payload))
        assert data.connection.scalar(select(func.count()).select_from(model)) == 2
    data.connection.execute(delete(MemoryWorkspace).where(MemoryWorkspace.workspace_id == first))
    for model in SHADOW_MODELS:
        assert data.connection.scalar(select(model.workspace_id)) == second
        assert data.connection.scalar(select(model.deleted)) is False
    data.connection.execute(text("DELETE FROM memory_chapter_tasks"))
    assert data.connection.scalar(select(func.count()).select_from(MemoryWorkspace)) == 0
    for model in SHADOW_MODELS:
        assert data.connection.scalar(select(func.count()).select_from(model)) == 0


def test_workspaces_require_a_real_task(shadow_schema: ShadowSchema):
    data = shadow_schema
    with pytest.raises(IntegrityError), data.connection.begin_nested():
        data.connection.execute(
            insert(MemoryWorkspace).values(
                memory_job_id=data.job_id,
                chapter_id=uuid4(),
                stage_num=0,
            )
        )


def test_tombstones_can_stage_deletions(shadow_schema: ShadowSchema):
    data = shadow_schema
    workspace_id = _workspace(data)
    for model, payload in _payloads(data):
        data.connection.execute(insert(model).values(workspace_id=workspace_id, deleted=True, **payload))
        assert data.connection.scalar(select(model.deleted)) is True


def test_active_term_names_are_unique_but_tombstones_allow_replacement(shadow_schema: ShadowSchema):
    data = shadow_schema
    workspace_id = _workspace(data)
    payload = {"workspace_id": workspace_id, "memory_group_id": data.group_id, "term": "Example"}
    original_id = uuid4()
    data.connection.execute(insert(ShadowTerm).values(term_id=original_id, **payload))
    with pytest.raises(IntegrityError), data.connection.begin_nested():
        data.connection.execute(insert(ShadowTerm).values(**payload))
    data.connection.execute(update(ShadowTerm).where(ShadowTerm.term_id == original_id).values(deleted=True))
    data.connection.execute(insert(ShadowTerm).values(**payload))
    assert data.connection.scalar(select(func.count()).select_from(ShadowTerm).where(~ShadowTerm.deleted)) == 1


def test_shadow_payloads_keep_published_content_constraints(shadow_schema: ShadowSchema):
    data = shadow_schema
    workspace_id = _workspace(data)
    for invalid in ("interval", "translation", "title", "rule", "summary"):
        payloads = _payloads(data)
        if invalid in ("interval", "summary"):
            model, payload = payloads[0]
            if invalid == "interval":
                payload["memory_end_num"] = payload["memory_start_num"]
            else:
                payload.update(memory_type=MemoryType.SUMMARY, plugin_name="continuity")
                data.connection.execute(insert(model).values(workspace_id=workspace_id, **payload))
                payload["memory_id"] = uuid4()
        elif invalid == "translation":
            model, payload = payloads[3]
            payload["translation"] = "   "
        else:
            model, payload = payloads[4]
            payload[invalid] = "   "
        with pytest.raises(IntegrityError), data.connection.begin_nested():
            data.connection.execute(insert(model).values(workspace_id=workspace_id, **payload))
