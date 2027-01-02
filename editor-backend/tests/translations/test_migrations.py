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
from sqlalchemy import Connection, Engine, delete, func, insert, inspect, select, text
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
    TranslationTaskAttempt,
)
from src.translations.types import TranslationTaskStatus

BACKEND_ROOT = Path(__file__).resolve().parents[2]
TRANSLATION_TASK_ATTEMPTS_REVISION = "cf605f8418b5"
CHECKED_TABLES = {TranslationTask.__tablename__, TranslationTaskAttempt.__tablename__}


def _script_directory() -> ScriptDirectory:
    alembic_cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    return ScriptDirectory.from_config(alembic_cfg)


def _upgrade_to(connection: Connection, target: str) -> None:
    revisions = list(reversed(list(_script_directory().walk_revisions("base", target))))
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
        _upgrade_to(connection, "head")
        try:
            yield connection
        finally:
            connection.execute(DropSchema(schema, cascade=True))


def test_translation_task_attempts_migration_matches_models_and_round_trips(migrated_schema: Connection) -> None:
    def include_object(obj, _name, kind, _reflected, _compare_to):
        return obj.name in CHECKED_TABLES if kind == "table" else obj.table.name in CHECKED_TABLES

    context = MigrationContext.configure(
        migrated_schema,
        opts={"include_object": include_object, "compare_server_default": True, "compare_type": True},
    )
    assert compare_metadata(context, Base.metadata) == []

    schema = migrated_schema.scalar(select(func.current_schema()))
    assert schema is not None
    attempts_rev = _script_directory().get_revision(TRANSLATION_TASK_ATTEMPTS_REVISION)
    assert attempts_rev is not None and attempts_rev.module is not None
    with Operations.context(MigrationContext.configure(migrated_schema)):
        attempts_rev.module.downgrade()
    inspector = inspect(migrated_schema)
    assert not inspector.has_table(TranslationTaskAttempt.__tablename__, schema=schema)
    assert inspector.has_table("translation_task_failures", schema=schema)
    task_cols = {col["name"] for col in inspector.get_columns("translation_tasks", schema=schema)}
    assert {"request_file_id", "provider_batch_id", "provider_output_id"} <= task_cols

    with Operations.context(MigrationContext.configure(migrated_schema)):
        attempts_rev.module.upgrade()
    inspector = inspect(migrated_schema)
    assert inspector.has_table(TranslationTaskAttempt.__tablename__, schema=schema)
    assert not inspector.has_table("translation_task_failures", schema=schema)
    task_cols = {col["name"] for col in inspector.get_columns("translation_tasks", schema=schema)}
    assert not ({"request_file_id", "provider_batch_id", "provider_output_id"} & task_cols)


def test_translation_task_attempts_migration_preserves_rows_and_backfills_attempts(test_engine: Engine) -> None:
    now = datetime.now(UTC)
    source_work_id, novel_id, job_id, stage_id = (uuid4() for _ in range(4))
    batches = [uuid4() for _ in range(5)]
    tasks = [uuid4() for _ in range(5)]

    with test_engine.begin() as connection:
        schema = "translations_migration_data_" + uuid4().hex
        connection.execute(CreateSchema(schema))
        connection.execute(select(func.set_config("search_path", schema + ",public", True)))
        try:
            attempts_rev = _script_directory().get_revision(TRANSLATION_TASK_ATTEMPTS_REVISION)
            assert (
                attempts_rev is not None
                and attempts_rev.module is not None
                and isinstance(attempts_rev.down_revision, str)
            )
            _upgrade_to(connection, attempts_rev.down_revision)

            connection.execute(
                insert(SourceWork).values(
                    source_work_id=source_work_id, source_work_title="Source", created_at=now, updated_at=now
                )
            )
            connection.execute(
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
            connection.execute(
                insert(TranslationJob).values(
                    job_id=job_id, novel_id=novel_id, config={"batch_size": 10}, created_at=now, updated_at=now
                )
            )
            connection.execute(
                insert(TranslationStage).values(
                    stage_id=stage_id,
                    job_id=job_id,
                    stage_num=1,
                    action="translate",
                    config={},
                    created_at=now,
                    updated_at=now,
                )
            )
            for idx, batch_id in enumerate(batches):
                connection.execute(
                    insert(TranslationBatch).values(
                        batch_id=batch_id, job_id=job_id, batch_num=idx, created_at=now, updated_at=now
                    )
                )

            # Task 0: failed finalizing with archived failure for current batch -> recovering (no duplicate attempt)
            # Task 1: failed finalizing with older archived failure + transient current batch -> processed + attempt 2
            # Task 2: failed processing with archived failure for current batch (BatchJobFailed) -> recovering
            # Task 3: failed processing with NO archived failure (transient poll) -> processing + attempt 1
            # Task 4: healthy live processing task -> processing + attempt 1
            task_specs = [
                (tasks[0], batches[0], "finalizing", "batch-archived-fin", "out-1", now, "boom"),
                (tasks[1], batches[1], "finalizing", "batch-transient-fin", "out-2", now, "boom"),
                (tasks[2], batches[2], "processing", "batch-archived-poll", None, now, "boom"),
                (tasks[3], batches[3], "processing", "batch-transient-poll", None, now, "boom"),
                (tasks[4], batches[4], "processing", "batch-live", None, None, None),
            ]
            for task_id, batch_id, status, provider_batch_id, provider_output_id, failed_at, error in task_specs:
                connection.execute(
                    text(
                        """
                        INSERT INTO translation_tasks
                            (task_id, stage_id, batch_id, status, provider_batch_id, provider_output_id, failed_at, error, created_at, updated_at)
                        VALUES
                            (:task_id, :stage_id, :batch_id, :status, :provider_batch_id, :provider_output_id, :failed_at, :error, :created_at, :updated_at)
                        """
                    ),
                    {
                        "task_id": task_id,
                        "stage_id": stage_id,
                        "batch_id": batch_id,
                        "status": status,
                        "provider_batch_id": provider_batch_id,
                        "provider_output_id": provider_output_id,
                        "failed_at": failed_at,
                        "error": error,
                        "created_at": now,
                        "updated_at": now,
                    },
                )

            failure_ids = [uuid4() for _ in range(3)]
            for failure_id, task_id, provider_batch_id in (
                (failure_ids[0], tasks[0], "batch-archived-fin"),
                (failure_ids[1], tasks[1], "batch-old-attempt"),
                (failure_ids[2], tasks[2], "batch-archived-poll"),
            ):
                connection.execute(
                    text(
                        """
                        INSERT INTO translation_task_failures
                            (failure_id, task_id, attempt_num, provider_batch_id, error, created_at, updated_at)
                        VALUES
                            (:failure_id, :task_id, 1, :provider_batch_id, 'failed', :created_at, :updated_at)
                        """
                    ),
                    {
                        "failure_id": failure_id,
                        "task_id": task_id,
                        "provider_batch_id": provider_batch_id,
                        "created_at": now,
                        "updated_at": now,
                    },
                )

            with Operations.context(MigrationContext.configure(connection)):
                attempts_rev.module.upgrade()

            statuses = dict(
                connection.execute(
                    select(TranslationTask.task_id, TranslationTask.status).where(TranslationTask.task_id.in_(tasks))
                ).all()
            )
            assert statuses == {
                tasks[0]: TranslationTaskStatus.RECOVERING,
                tasks[1]: TranslationTaskStatus.PROCESSED,
                tasks[2]: TranslationTaskStatus.RECOVERING,
                tasks[3]: TranslationTaskStatus.PROCESSING,
                tasks[4]: TranslationTaskStatus.PROCESSING,
            }

            rows = connection.execute(
                select(
                    TranslationTaskAttempt.task_id,
                    TranslationTaskAttempt.attempt_num,
                    TranslationTaskAttempt.provider_batch_id,
                    TranslationTaskAttempt.provider_output_id,
                    TranslationTaskAttempt.error,
                ).order_by(TranslationTaskAttempt.task_id, TranslationTaskAttempt.attempt_num)
            ).all()
            by_task: dict = {}
            for task_id, attempt_num, batch_id, output_id, err in rows:
                by_task.setdefault(task_id, []).append((attempt_num, batch_id, output_id, err))

            assert by_task == {
                tasks[0]: [(1, "batch-archived-fin", None, "failed")],
                tasks[1]: [
                    (1, "batch-old-attempt", None, "failed"),
                    (2, "batch-transient-fin", "out-2", None),
                ],
                tasks[2]: [(1, "batch-archived-poll", None, "failed")],
                tasks[3]: [(1, "batch-transient-poll", None, None)],
                tasks[4]: [(1, "batch-live", None, None)],
            }
            preserved = set(connection.scalars(select(TranslationTaskAttempt.attempt_id)).all())
            assert set(failure_ids) <= preserved
        finally:
            connection.execute(DropSchema(schema, cascade=True))


def test_translation_task_attempts_constraints_and_collect_statuses(migrated_schema: Connection) -> None:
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
            status=TranslationTaskStatus.COLLECTING,
            created_at=now,
            updated_at=now,
        )
    )
    migrated_schema.execute(
        insert(TranslationTaskAttempt).values(
            task_id=task_id,
            attempt_num=1,
            provider_batch_id="batch-1",
            provider_output_id="output-1",
            provider_batch_error="provider failed",
            error="1 chapter failed",
            created_at=now,
            updated_at=now,
        )
    )

    with pytest.raises(IntegrityError), migrated_schema.begin_nested():
        migrated_schema.execute(
            insert(TranslationTaskAttempt).values(task_id=task_id, attempt_num=1, created_at=now, updated_at=now)
        )

    with pytest.raises(IntegrityError), migrated_schema.begin_nested():
        migrated_schema.execute(
            insert(TranslationTaskAttempt).values(task_id=task_id, attempt_num=0, created_at=now, updated_at=now)
        )

    migrated_schema.execute(delete(TranslationTask).where(TranslationTask.task_id == task_id))
    assert migrated_schema.scalar(select(func.count()).select_from(TranslationTaskAttempt)) == 0


def test_head_index_migration_round_trips(migrated_schema: Connection) -> None:
    expected_indexes = {
        ("auto_labels", "ix_auto_labels_run_id_status"),
        ("chapters", "ix_chapters_novel_id_chapter_num"),
        ("label_datas", "ix_label_datas_chapter_content_id"),
        ("memories", "ix_memories_group_plugin_type_mark"),
        ("memory_chapter_tasks", "ix_memory_chapter_tasks_unfinished"),
        ("translation_jobs", "ix_translation_jobs_novel_id_created_at"),
    }
    schema = migrated_schema.scalar(select(func.current_schema()))
    assert schema is not None

    def present_indexes() -> set[tuple[str, str]]:
        inspector = inspect(migrated_schema)
        return {
            (table, idx["name"])
            for table in {t for t, _ in expected_indexes}
            for idx in inspector.get_indexes(table, schema=schema)
            if idx["name"] is not None
        }

    assert expected_indexes <= present_indexes()

    head = _script_directory().get_revision("head")
    assert head is not None and head.module is not None
    with Operations.context(MigrationContext.configure(migrated_schema)):
        head.module.downgrade()
    assert not (expected_indexes & present_indexes())

    with Operations.context(MigrationContext.configure(migrated_schema)):
        head.module.upgrade()
    assert expected_indexes <= present_indexes()
