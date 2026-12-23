"""User-facing job controls; database transitions commit before queue dispatch."""

import logging
from collections.abc import Awaitable, Callable
from functools import partial
from typing import Literal
from uuid import UUID

from pydantic import TypeAdapter
from sqlalchemy import DateTime, and_, case, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.auth.models import User
from src.memory.models import MemoryGroup
from src.novels.models import Novel
from src.novels.permissions import novel_mod_access_select
from src.translations.actions.registry import ACTION_CALLBACKS, resume_step, resume_step_sql
from src.translations.models import TranslationBatch, TranslationJob, TranslationStage, TranslationTask
from src.translations.schemas import (
    TranslationBatchRead,
    TranslationControlResult,
    TranslationJobCreate,
    TranslationJobRead,
    TranslationStageRead,
    TranslationTaskRead,
)
from src.translations.tasks.jobs import create_job
from src.translations.tasks.retry import CANCELLED_ERROR, retry_failed_tasks
from src.translations.types import ActionName
from src.translations.types import TranslationTaskStatus as State

logger = logging.getLogger(__name__)
type Control = Literal["start", "resume", "cancel", "retry"]


class TranslationNotFoundError(LookupError):
    pass


async def get_job(db: AsyncSession, user: User, job_id: UUID) -> TranslationJob:
    query = (
        select(TranslationJob)
        .join(Novel, Novel.novel_id == TranslationJob.novel_id)
        .where(TranslationJob.job_id == job_id)
    )
    job = await db.scalar(novel_mod_access_select(query, user, edit_only=True))
    if job is None:
        raise TranslationNotFoundError("Translation job not found")
    return job


async def create_translation_job(db: AsyncSession, user: User, request: TranslationJobCreate) -> UUID:
    if (
        await db.scalar(
            novel_mod_access_select(
                select(Novel.novel_id).where(Novel.novel_id == request.novel_id), user, edit_only=True
            )
        )
        is None
    ):
        raise TranslationNotFoundError("Novel not found")
    group_ids = {source.memory_group_id for source in request.inputs.values()}
    if group_ids:
        found = set(
            await db.scalars(
                select(MemoryGroup.memory_group_id).where(
                    MemoryGroup.memory_group_id.in_(group_ids),
                    MemoryGroup.novel_id == request.novel_id,
                )
            )
        )
        if found != group_ids:
            raise ValueError("Memory groups must belong to the job's novel")
    return await create_job(db, request)


async def read_translation_job(db: AsyncSession, user: User, job_id: UUID) -> TranslationJobRead:
    job = await get_job(db, user, job_id)
    stages = (
        await db.scalars(
            select(TranslationStage).where(TranslationStage.job_id == job_id).order_by(TranslationStage.stage_num)
        )
    ).all()
    batches = (
        await db.scalars(
            select(TranslationBatch).where(TranslationBatch.job_id == job_id).order_by(TranslationBatch.batch_num)
        )
    ).all()
    tasks = (
        await db.scalars(
            select(TranslationTask)
            .join(TranslationStage, TranslationStage.stage_id == TranslationTask.stage_id)
            .where(TranslationStage.job_id == job_id)
            .order_by(TranslationTask.batch_id, TranslationStage.stage_num)
        )
    ).all()
    return TranslationJobRead(
        job_id=job.job_id,
        novel_id=job.novel_id,
        config=job.config,
        stages=[TranslationStageRead.model_validate(stage) for stage in stages],
        batches=[TranslationBatchRead.model_validate(batch) for batch in batches],
        tasks=[TranslationTaskRead.model_validate(task) for task in tasks],
    )


def _cancel_statement(job_id: UUID, batch_id: UUID | None):
    """Cancel every unfinished task in scope and return affected batch IDs.

    Revoke live claims and mark future tasks too, so neither an in-flight
    worker nor a stage handoff can continue the cancelled pipeline. Direct
    predicates are rechecked by PostgreSQL if a worker completes while the
    UPDATE waits.
    """
    task = TranslationTask
    statement = update(task).where(
        task.stage_id == TranslationStage.stage_id,
        TranslationStage.job_id == job_id,
        task.status != State.COMPLETE,
    )
    if batch_id is not None:
        statement = statement.where(task.batch_id == batch_id)
    return (
        statement.values(
            failed_at=func.clock_timestamp(), error=CANCELLED_ERROR, claim_token=None, claim_expires_at=None
        )
        .returning(task.batch_id)
        .execution_options(synchronize_session=False)
    )


def _start_or_resume_statement(job_id: UUID, operation: Literal["start", "resume"], batch_id: UUID | None):
    """Build the UPDATE for job-wide or single-batch start/resume.

    Skip completed tasks, failed batches, and batches with live claims, then
    rank unfinished tasks by stage to dispatch only the first unfinished task
    in each batch. Compare the target row with its snapshot before updating so
    concurrent worker progress is not overwritten.
    """
    task = TranslationTask
    scope = [TranslationStage.job_id == job_id, task.status != State.COMPLETE]
    if batch_id is not None:
        scope.append(task.batch_id == batch_id)
    live = and_(task.claim_token.is_not(None), task.claim_expires_at > func.clock_timestamp())
    snapshot = (
        select(
            task.task_id,
            task.batch_id,
            task.status.label("old_status"),
            task.claim_token.label("old_token"),
            task.claim_expires_at.label("old_expiry"),
            task.failed_at.label("old_failure"),
            task.next_poll_at.label("old_next_poll"),
            TranslationStage.action,
            TranslationStage.stage_num,
            func.row_number().over(partition_by=task.batch_id, order_by=TranslationStage.stage_num).label("position"),
            func.bool_or(live).over(partition_by=task.batch_id).label("live_batch"),
            func.bool_or(task.failed_at.is_not(None)).over(partition_by=task.batch_id).label("failed_batch"),
            resume_step_sql(TranslationStage.action, task.status).label("restart"),
        )
        .join(TranslationStage, TranslationStage.stage_id == task.stage_id)
        .join(TranslationBatch, TranslationBatch.batch_id == task.batch_id)
        .where(*scope)
        .cte("control_candidates")
    )
    eligible = [
        task.task_id == snapshot.c.task_id,
        snapshot.c.live_batch.is_(False),
        snapshot.c.failed_batch.is_(False),
        snapshot.c.position == 1,
        snapshot.c.restart.is_not(None),
        task.status == snapshot.c.old_status,
        task.claim_token.is_not_distinct_from(snapshot.c.old_token),
        task.claim_expires_at.is_not_distinct_from(snapshot.c.old_expiry),
        task.failed_at.is_not_distinct_from(snapshot.c.old_failure),
        task.next_poll_at.is_not_distinct_from(snapshot.c.old_next_poll),
        or_(task.claim_token.is_(None), task.claim_expires_at <= func.clock_timestamp()),
    ]
    if operation == "start":
        eligible.extend([snapshot.c.stage_num == 0, task.status == State.READY])
    statement = (
        update(task)
        .where(*eligible)
        .values(
            status=snapshot.c.restart,
            next_poll_at=case((snapshot.c.restart != task.status, None), else_=task.next_poll_at),
            claim_token=None,
            claim_expires_at=None,
        )
    )
    poll_in = task.next_poll_at - func.clock_timestamp(type_=DateTime(timezone=True))
    return statement.returning(
        task.task_id, task.batch_id, snapshot.c.action, task.status, poll_in.label("poll_in")
    ).execution_options(synchronize_session=False)


async def control_translation_job(
    db: AsyncSession,
    user: User,
    job_id: UUID,
    operation: Control,
    *,
    batch_id: UUID | None = None,
) -> TranslationControlResult:
    result = TranslationControlResult()
    dispatches: list[tuple[UUID, Callable[[UUID], Awaitable[None]]]] = []
    try:
        await get_job(db, user, job_id)
        if (
            batch_id is not None
            and await db.scalar(
                select(TranslationBatch.batch_id).where(
                    TranslationBatch.job_id == job_id,
                    TranslationBatch.batch_id == batch_id,
                )
            )
            is None
        ):
            raise TranslationNotFoundError("Translation batch not found")
        if operation == "cancel":
            result.affected_batch_ids = list(dict.fromkeys(await db.scalars(_cancel_statement(job_id, batch_id))))
        elif operation == "retry":
            items = await retry_failed_tasks(db, job_id, batch_id=batch_id)
            result.affected_batch_ids = list(dict.fromkeys(item.batch_id for item in items))
            for item in items:
                dispatches.append((item.task_id, partial(item.step.dispatch, delay=item.delay)))
        else:
            rows = (await db.execute(_start_or_resume_statement(job_id, operation, batch_id))).all()
            result.affected_batch_ids = list(dict.fromkeys(row[1] for row in rows))
            for row in rows:
                task_id, _, name, state, poll_in = row
                action = TypeAdapter(ActionName).validate_python(name)
                cb = ACTION_CALLBACKS[action]
                if operation == "start":
                    dispatches.append((task_id, cb.entrypoint))
                else:
                    step = resume_step(action, State(state))
                    if step is not None:
                        dispatches.append((task_id, partial(step.dispatch, delay=poll_in)))
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    for task_id, cor in dispatches:
        try:
            await cor(task_id)
        except Exception:
            logger.exception("Translation dispatch failed for task %s", task_id)
            result.dispatch_failed_task_ids.append(task_id)
        else:
            result.dispatched_task_ids.append(task_id)
    return result
