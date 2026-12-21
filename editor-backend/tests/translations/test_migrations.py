from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import Connection, Engine, delete, func, insert, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.schema import CreateSchema, DropSchema

from src.models import Base
from src.novels.constants import NovelType
from src.novels.models import Novel, SourceWork
from src.translations.models import (
    TranslationBatch,
    TranslationJob,
    TranslationStage,
    TranslationTask,
    TranslationTaskFailure,
)
from src.translations.types import TranslationTaskStatus

BACKEND_ROOT = Path(__file__).resolve().parents[2]
FAILURE_TABLES = {TranslationTaskFailure.__tablename__}


def _script_directory() -> ScriptDirectory:
    alembic_cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    return ScriptDirectory.from_config(alembic_cfg)


def _upgrade_head(connection: Connection) -> None:
    revisions = list(reversed(list(_script_directory().walk_revisions("base", "head"))))
    with Operations.context(MigrationContext.configure(connection)):
        for rev in revisions:
            assert rev.module is not None
            rev.module.upgrade()


@pytest.fixture
def migrated_schema(test_engine: Engine) -> Iterator[Connection]:
    with test_engine.begin() as connection:
        schema = "translations_migration_test_" + uuid4().hex
        connection.execute(CreateSchema(schema))
        connection.execute(select(func.set_config("search_path", schema + ",public", True)))
        _upgrade_head(connection)
        try:
            yield connection
        finally:
            connection.execute(DropSchema(schema, cascade=True))


def test_translation_task_failures_migration_matches_models_and_round_trips(migrated_schema: Connection) -> None:
    def include_object(obj, _name, kind, _reflected, _compare_to):
        return obj.name in FAILURE_TABLES if kind == "table" else obj.table.name in FAILURE_TABLES

    context = MigrationContext.configure(
        migrated_schema,
        opts={"include_object": include_object, "compare_server_default": True},
    )
    assert compare_metadata(context, Base.metadata) == []

    schema = migrated_schema.scalar(select(func.current_schema()))
    assert schema is not None
    head = _script_directory().get_revision("head")
    assert head is not None and head.module is not None
    with Operations.context(MigrationContext.configure(migrated_schema)):
        head.module.downgrade()
    assert not inspect(migrated_schema).has_table(TranslationTaskFailure.__tablename__, schema=schema)

    with Operations.context(MigrationContext.configure(migrated_schema)):
        head.module.upgrade()
    assert inspect(migrated_schema).has_table(TranslationTaskFailure.__tablename__, schema=schema)


def test_translation_task_failures_constraints_and_recovering_status(migrated_schema: Connection) -> None:
    now = datetime.now(UTC)
    source_work_id, novel_id, job_id, stage_id, batch_id, task_id = (uuid4() for _ in range(6))

    migrated_schema.execute(
        insert(SourceWork).values(
            source_work_id=source_work_id, source_work_title="Source", created_at=now, updated_at=now
        )
    )
    migrated_schema.execute(
        insert(Novel).values(
            novel_id=novel_id,
            novel_title="Novel",
            novel_type=NovelType.ORIGINAL,
            source_work_id=source_work_id,
            language_code="en",
            created_at=now,
            updated_at=now,
        )
    )
    migrated_schema.execute(
        insert(TranslationJob).values(
            job_id=job_id, novel_id=novel_id, config={"batch_size": 10}, created_at=now, updated_at=now
        )
    )
    migrated_schema.execute(
        insert(TranslationStage).values(
            stage_id=stage_id, job_id=job_id, stage_num=1, action="translate", config={}, created_at=now, updated_at=now
        )
    )
    migrated_schema.execute(
        insert(TranslationBatch).values(batch_id=batch_id, job_id=job_id, batch_num=0, created_at=now, updated_at=now)
    )
    migrated_schema.execute(
        insert(TranslationTask).values(
            task_id=task_id,
            stage_id=stage_id,
            batch_id=batch_id,
            status=TranslationTaskStatus.RECOVERING,
            created_at=now,
            updated_at=now,
        )
    )

    migrated_schema.execute(
        insert(TranslationTaskFailure).values(
            task_id=task_id,
            attempt_num=1,
            provider_batch_id="batch-1",
            provider_output_id="output-1",
            error="1 chapter failed",
            created_at=now,
            updated_at=now,
        )
    )

    with pytest.raises(IntegrityError), migrated_schema.begin_nested():
        migrated_schema.execute(
            insert(TranslationTaskFailure).values(task_id=task_id, attempt_num=1, created_at=now, updated_at=now)
        )

    with pytest.raises(IntegrityError), migrated_schema.begin_nested():
        migrated_schema.execute(
            insert(TranslationTaskFailure).values(task_id=task_id, attempt_num=0, created_at=now, updated_at=now)
        )

    migrated_schema.execute(delete(TranslationTask).where(TranslationTask.task_id == task_id))
    assert migrated_schema.scalar(select(func.count()).select_from(TranslationTaskFailure)) == 0
