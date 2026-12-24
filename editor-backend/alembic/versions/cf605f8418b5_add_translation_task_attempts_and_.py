"""add translation task attempts and collect statuses

Revision ID: cf605f8418b5
Revises: fe8bd41f8e21
Create Date: 2026-12-24 01:48:50.278330+00:00

"""

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision = "cf605f8418b5"
down_revision = "fe8bd41f8e21"
branch_labels = None
depends_on = None

_TASK_STATUS_NEW = sa.Enum(
    "waiting",
    "ready",
    "preparing",
    "prepared",
    "submitting",
    "processing",
    "processed",
    "collecting",
    "collected",
    "finalizing",
    "recovering",
    "complete",
    name="translationtaskstatus",
    native_enum=False,
    length=16,
)

_CONSTRAINT_RENAMES = (
    ("pk_translation_task_failures", "pk_translation_task_attempts"),
    ("uq_translation_task_failures_task_id_attempt_num", "uq_translation_task_attempts_task_id_attempt_num"),
    ("ck_translation_task_failure_attempt_num", "ck_translation_task_attempt_attempt_num"),
    ("fk_translation_task_failures_task_id", "fk_translation_task_attempts_task_id"),
    ("fk_translation_task_failures_request_file_id", "fk_translation_task_attempts_request_file_id"),
    ("fk_translation_task_failures_partial_output_file_id", "fk_translation_task_attempts_attempt_output_file_id"),
    ("fk_translation_task_failures_error_file_id", "fk_translation_task_attempts_error_file_id"),
)


def upgrade():
    op.rename_table("translation_task_failures", "translation_task_attempts")
    op.alter_column("translation_task_attempts", "failure_id", new_column_name="attempt_id")
    op.alter_column("translation_task_attempts", "partial_output_file_id", new_column_name="attempt_output_file_id")
    for old_name, new_name in _CONSTRAINT_RENAMES:
        op.execute(f"ALTER TABLE translation_task_attempts RENAME CONSTRAINT {old_name} TO {new_name}")
    op.execute("ALTER INDEX ix_translation_task_failures_task_id RENAME TO ix_translation_task_attempts_task_id")
    op.add_column("translation_task_attempts", sa.Column("provider_batch_error", sa.Text(), nullable=True))

    op.alter_column(
        "translation_tasks",
        "status",
        existing_type=sa.VARCHAR(length=10),
        type_=_TASK_STATUS_NEW,
        existing_nullable=False,
    )

    # Failed processing/finalizing tasks whose current attempt is already archived move to recovering.
    op.execute(
        """
        UPDATE translation_tasks t
        SET status = 'recovering'
        WHERE t.status IN ('processing', 'finalizing')
          AND t.failed_at IS NOT NULL
          AND EXISTS (
              SELECT 1
              FROM translation_task_attempts a
              WHERE a.task_id = t.task_id
                AND (
                    (t.provider_batch_id IS NOT NULL AND a.provider_batch_id = t.provider_batch_id)
                    OR (
                        t.provider_batch_id IS NULL
                        AND t.provider_output_id IS NOT NULL
                        AND a.provider_output_id = t.provider_output_id
                    )
                )
          )
        """
    )

    # Backfill active attempt rows for in-flight tasks before dropping per-attempt columns from translation_tasks.
    op.execute(
        """
        INSERT INTO translation_task_attempts (
            task_id,
            attempt_num,
            request_file_id,
            provider_batch_id,
            provider_output_id,
            created_at,
            updated_at
        )
        SELECT
            t.task_id,
            COALESCE(
                (SELECT MAX(a.attempt_num) FROM translation_task_attempts a WHERE a.task_id = t.task_id),
                0
            ) + 1,
            t.request_file_id,
            t.provider_batch_id,
            t.provider_output_id,
            t.created_at,
            t.updated_at
        FROM translation_tasks t
        WHERE t.status IN ('prepared', 'submitting', 'processing', 'processed', 'finalizing')
          AND (
              t.request_file_id IS NOT NULL
              OR t.provider_batch_id IS NOT NULL
              OR t.provider_output_id IS NOT NULL
          )
        """
    )

    # Remaining failed finalizing batch tasks had transient pre-archive errors and should enter collect first.
    op.execute(
        """
        UPDATE translation_tasks t
        SET status = 'processed'
        WHERE t.status = 'finalizing'
          AND t.failed_at IS NOT NULL
          AND EXISTS (SELECT 1 FROM translation_task_attempts a WHERE a.task_id = t.task_id)
        """
    )

    op.drop_constraint(op.f("fk_translation_tasks_request_file_id"), "translation_tasks", type_="foreignkey")
    op.drop_column("translation_tasks", "provider_output_id")
    op.drop_column("translation_tasks", "provider_batch_id")
    op.drop_column("translation_tasks", "request_file_id")


def downgrade():
    op.add_column("translation_tasks", sa.Column("request_file_id", sa.UUID(), nullable=True))
    op.add_column("translation_tasks", sa.Column("provider_batch_id", sa.Text(), nullable=True))
    op.add_column("translation_tasks", sa.Column("provider_output_id", sa.Text(), nullable=True))
    op.create_foreign_key(
        op.f("fk_translation_tasks_request_file_id"),
        "translation_tasks",
        "stored_files",
        ["request_file_id"],
        ["file_id"],
    )
    op.alter_column(
        "translation_tasks",
        "status",
        existing_type=_TASK_STATUS_NEW,
        type_=sa.VARCHAR(length=10),
        existing_nullable=False,
    )

    op.drop_column("translation_task_attempts", "provider_batch_error")
    op.execute("ALTER INDEX ix_translation_task_attempts_task_id RENAME TO ix_translation_task_failures_task_id")
    for old_name, new_name in reversed(_CONSTRAINT_RENAMES):
        op.execute(f"ALTER TABLE translation_task_attempts RENAME CONSTRAINT {new_name} TO {old_name}")
    op.alter_column("translation_task_attempts", "attempt_output_file_id", new_column_name="partial_output_file_id")
    op.alter_column("translation_task_attempts", "attempt_id", new_column_name="failure_id")
    op.rename_table("translation_task_attempts", "translation_task_failures")
