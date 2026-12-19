"""Permission-aware service operations for memory-agent jobs."""

from uuid import UUID

from sqlalchemy import delete, func, or_, select, tuple_, update
from sqlalchemy.exc import NoResultFound
from sqlalchemy.ext.asyncio import AsyncSession

from src.auth.models import User
from src.memory.agent import schemas
from src.memory.agent.config import JobParams, job_params_adapter
from src.memory.agent.dispatch.dispatcher import MemoryAgentDispatcher
from src.memory.agent.tasks.jobs import abort_job as abort_job_claim
from src.memory.agent.tasks.jobs import make_job, reset_failed_task, reset_failed_tasks
from src.memory.agent.tasks.schedule import get_schedule
from src.memory.exceptions import (
    MemoryAgentEnqueueFailedException,
    MemoryChapterTaskNotFoundException,
    MemoryChapterTaskStateException,
    MemoryGroupNotFoundException,
    MemoryJobNotFoundException,
    MemoryJobStateException,
)
from src.memory.models import MemoryChapterTask as MemoryChapterTaskModel
from src.memory.models import MemoryGroup
from src.memory.models import MemoryJob as MemoryJobModel
from src.memory.permissions import memory_group_mod_access_select
from src.memory.types import JobStatus
from src.novels.models import Chapter

memory_job_task_counts = (
    select(
        MemoryChapterTaskModel.memory_job_id,
        func.count().filter(MemoryChapterTaskModel.task_status == JobStatus.PENDING).label("pending"),
        func.count().filter(MemoryChapterTaskModel.task_status == JobStatus.PROCESSING).label("processing"),
        func.count().filter(MemoryChapterTaskModel.task_status == JobStatus.COMPLETED).label("completed"),
        func.count().filter(MemoryChapterTaskModel.task_status == JobStatus.FAILED).label("failed"),
    )
    .group_by(MemoryChapterTaskModel.memory_job_id)
    .subquery()
)


async def create_job(
    db: AsyncSession,
    user: User,
    memory_group_id: UUID,
    start_chapter_num: int | None,
    end_chapter_num: int | None,
    params: JobParams,
) -> schemas.MemoryJob:
    """Create a pending job for chapters in an editable memory group."""
    statement = select(MemoryGroup).where(MemoryGroup.memory_group_id == memory_group_id)
    statement = memory_group_mod_access_select(statement, user, edit_only=True)
    try:
        (await db.execute(statement)).scalar_one()
    except NoResultFound as exc:
        raise MemoryGroupNotFoundException(f"Memory group {memory_group_id} not found or not accessible.") from exc

    memory_job_id = await make_job(db, memory_group_id, start_chapter_num, end_chapter_num, params)
    return await query_job(db, user, memory_job_id)


async def query_jobs(db: AsyncSession, user: User, memory_group_id: UUID) -> list[schemas.MemoryJob]:
    """Return jobs belonging to an accessible memory group, newest first."""
    group_statement = select(MemoryGroup).where(MemoryGroup.memory_group_id == memory_group_id)
    group_statement = memory_group_mod_access_select(group_statement, user)
    try:
        (await db.execute(group_statement)).scalar_one()
    except NoResultFound as exc:
        raise MemoryGroupNotFoundException(f"Memory group {memory_group_id} not found or not accessible.") from exc

    statement = (
        select(MemoryJobModel)
        .where(MemoryJobModel.memory_group_id == memory_group_id)
        .order_by(MemoryJobModel.created_at.desc(), MemoryJobModel.memory_job_id)
    )
    return [schemas.MemoryJob.model_validate(job) for job in (await db.scalars(statement)).all()]


async def query_job(db: AsyncSession, user: User, memory_job_id: UUID) -> schemas.MemoryJob:
    """Return one accessible memory-agent job without exposing its claim token."""
    statement = (
        select(MemoryJobModel)
        .join(MemoryGroup, MemoryGroup.memory_group_id == MemoryJobModel.memory_group_id)
        .where(MemoryJobModel.memory_job_id == memory_job_id)
    )
    statement = memory_group_mod_access_select(statement, user)
    try:
        return schemas.MemoryJob.model_validate((await db.execute(statement)).scalar_one())
    except NoResultFound as exc:
        raise MemoryJobNotFoundException(f"Memory job {memory_job_id} not found or not accessible.") from exc


async def query_job_summaries(
    db: AsyncSession,
    user: User,
    memory_group_id: UUID,
) -> schemas.MemoryJobSummaryList:
    """Return aggregate task progress for jobs in an accessible memory group."""
    group_statement = select(MemoryGroup).where(MemoryGroup.memory_group_id == memory_group_id)
    group_statement = memory_group_mod_access_select(group_statement, user)
    try:
        (await db.execute(group_statement)).scalar_one()
    except NoResultFound as exc:
        raise MemoryGroupNotFoundException(f"Memory group {memory_group_id} not found or not accessible.") from exc

    statement = (
        select(
            MemoryJobModel,
            func.coalesce(memory_job_task_counts.c.pending, 0),
            func.coalesce(memory_job_task_counts.c.processing, 0),
            func.coalesce(memory_job_task_counts.c.completed, 0),
            func.coalesce(memory_job_task_counts.c.failed, 0),
            func.coalesce(MemoryJobModel.claim_expires_at >= func.now(), False),
        )
        .outerjoin(
            memory_job_task_counts,
            memory_job_task_counts.c.memory_job_id == MemoryJobModel.memory_job_id,
        )
        .where(MemoryJobModel.memory_group_id == memory_group_id)
        .order_by(MemoryJobModel.created_at.desc(), MemoryJobModel.memory_job_id)
    )
    server_time = (await db.execute(select(func.now()))).scalar_one()
    return schemas.MemoryJobSummaryList(
        server_time=server_time,
        summaries=[
            schemas.MemoryJobSummary(
                job=schemas.MemoryJob.model_validate(job),
                task_counts=schemas.MemoryChapterTaskCounts(
                    pending=pending,
                    processing=processing,
                    completed=completed,
                    failed=failed,
                ),
                is_claimed=is_claimed,
            )
            for job, pending, processing, completed, failed, is_claimed in (await db.execute(statement)).all()
        ],
    )


async def query_job_summary(db: AsyncSession, user: User, memory_job_id: UUID) -> schemas.MemoryJobSummarySnapshot:
    """Return aggregate task progress for one accessible memory-agent job."""
    statement = (
        select(
            MemoryJobModel,
            func.coalesce(memory_job_task_counts.c.pending, 0),
            func.coalesce(memory_job_task_counts.c.processing, 0),
            func.coalesce(memory_job_task_counts.c.completed, 0),
            func.coalesce(memory_job_task_counts.c.failed, 0),
            func.coalesce(MemoryJobModel.claim_expires_at >= func.now(), False),
        )
        .outerjoin(
            memory_job_task_counts,
            memory_job_task_counts.c.memory_job_id == MemoryJobModel.memory_job_id,
        )
        .join(MemoryGroup, MemoryGroup.memory_group_id == MemoryJobModel.memory_group_id)
        .where(MemoryJobModel.memory_job_id == memory_job_id)
    )
    statement = memory_group_mod_access_select(statement, user)
    try:
        job, pending, processing, completed, failed, is_claimed = (await db.execute(statement)).one()
    except NoResultFound as exc:
        raise MemoryJobNotFoundException(f"Memory job {memory_job_id} not found or not accessible.") from exc
    server_time = (await db.execute(select(func.now()))).scalar_one()
    return schemas.MemoryJobSummarySnapshot(
        server_time=server_time,
        summary=schemas.MemoryJobSummary(
            job=schemas.MemoryJob.model_validate(job),
            task_counts=schemas.MemoryChapterTaskCounts(
                pending=pending,
                processing=processing,
                completed=completed,
                failed=failed,
            ),
            is_claimed=is_claimed,
        ),
    )


async def query_tasks(
    db: AsyncSession,
    user: User,
    memory_job_id: UUID,
    skip: int = 0,
    limit: int = 100,
    task_status: JobStatus | None = None,
) -> schemas.MemoryChapterTaskPage:
    """Return a page of a job's chapter tasks in the order its schedule runs them."""
    job_statement = (
        select(MemoryJobModel.job_params)
        .join(MemoryGroup, MemoryGroup.memory_group_id == MemoryJobModel.memory_group_id)
        .where(MemoryJobModel.memory_job_id == memory_job_id)
    )
    job_statement = memory_group_mod_access_select(job_statement, user)
    try:
        job_params = (await db.execute(job_statement)).scalar_one()
    except NoResultFound as exc:
        raise MemoryJobNotFoundException(f"Memory job {memory_job_id} not found or not accessible.") from exc
    schedule = get_schedule(job_params_adapter.validate_python(job_params))

    filters = [MemoryChapterTaskModel.memory_job_id == memory_job_id]
    if task_status is not None:
        filters.append(MemoryChapterTaskModel.task_status == task_status)

    rows = (
        await db.execute(
            select(
                MemoryChapterTaskModel.memory_job_id,
                MemoryChapterTaskModel.chapter_id,
                MemoryChapterTaskModel.stage_num,
                Chapter.chapter_num,
                MemoryChapterTaskModel.task_status,
                MemoryChapterTaskModel.attempt_count,
                MemoryChapterTaskModel.created_at,
                MemoryChapterTaskModel.updated_at,
            )
            .join(Chapter, Chapter.chapter_id == MemoryChapterTaskModel.chapter_id)
            .where(*filters)
            .order_by(*schedule.run_order())
            .offset(skip)
            .limit(limit)
        )
    ).mappings()
    count = await db.scalar(select(func.count()).select_from(MemoryChapterTaskModel).where(*filters))
    return schemas.MemoryChapterTaskPage(
        count=count or 0,
        rows=[schemas.MemoryChapterTask.model_validate(row) for row in rows],
    )


async def query_task(
    db: AsyncSession,
    user: User,
    memory_job_id: UUID,
    chapter_id: UUID,
    stage_num: int = 0,
) -> schemas.MemoryChapterTask:
    """Return one accessible chapter task."""
    statement = (
        select(
            MemoryChapterTaskModel.memory_job_id,
            MemoryChapterTaskModel.chapter_id,
            MemoryChapterTaskModel.stage_num,
            Chapter.chapter_num,
            MemoryChapterTaskModel.task_status,
            MemoryChapterTaskModel.attempt_count,
            MemoryChapterTaskModel.created_at,
            MemoryChapterTaskModel.updated_at,
        )
        .join(MemoryJobModel, MemoryJobModel.memory_job_id == MemoryChapterTaskModel.memory_job_id)
        .join(MemoryGroup, MemoryGroup.memory_group_id == MemoryJobModel.memory_group_id)
        .join(Chapter, Chapter.chapter_id == MemoryChapterTaskModel.chapter_id)
        .where(
            MemoryChapterTaskModel.memory_job_id == memory_job_id,
            MemoryChapterTaskModel.chapter_id == chapter_id,
            MemoryChapterTaskModel.stage_num == stage_num,
        )
    )
    statement = memory_group_mod_access_select(statement, user)
    try:
        return schemas.MemoryChapterTask.model_validate((await db.execute(statement)).mappings().one())
    except NoResultFound as exc:
        raise MemoryChapterTaskNotFoundException(
            f"Memory task for job {memory_job_id} and chapter {chapter_id} not found or not accessible."
        ) from exc


async def start_job(
    db: AsyncSession,
    user: User,
    dispatcher: MemoryAgentDispatcher,
    memory_job_id: UUID,
) -> schemas.MemoryJob:
    """Publish a job containing pending or abandoned processing work."""
    statement = (
        select(MemoryJobModel)
        .join(MemoryGroup, MemoryGroup.memory_group_id == MemoryJobModel.memory_group_id)
        .where(MemoryJobModel.memory_job_id == memory_job_id)
    )
    statement = memory_group_mod_access_select(statement, user, edit_only=True)
    try:
        job = (await db.execute(statement)).scalar_one()
    except NoResultFound as exc:
        raise MemoryJobNotFoundException(f"Memory job {memory_job_id} not found or not accessible.") from exc

    has_runnable_task = await db.scalar(
        select(MemoryChapterTaskModel.chapter_id)
        .where(
            MemoryChapterTaskModel.memory_job_id == memory_job_id,
            MemoryChapterTaskModel.task_status.in_((JobStatus.PENDING, JobStatus.PROCESSING)),
        )
        .limit(1)
    )
    if has_runnable_task is None:
        raise MemoryJobStateException(f"Memory job {memory_job_id} has no runnable tasks.")
    schedule = get_schedule(job_params_adapter.validate_python(job.job_params))
    first_unfinished = await db.scalar(
        select(MemoryChapterTaskModel.task_status).where(
            MemoryChapterTaskModel.memory_job_id == memory_job_id,
            tuple_(MemoryChapterTaskModel.chapter_id, MemoryChapterTaskModel.stage_num).in_(
                schedule.next_unfinished(memory_job_id)
            ),
        )
    )
    if first_unfinished == JobStatus.FAILED:
        raise MemoryJobStateException("Retry the failed stage before starting remaining work.")
    await dispatcher.aenqueue_job(memory_job_id)
    return schemas.MemoryJob.model_validate(job)


async def start_task(
    db: AsyncSession,
    user: User,
    dispatcher: MemoryAgentDispatcher,
    memory_job_id: UUID,
    chapter_id: UUID,
    stage_num: int = 0,
) -> schemas.MemoryChapterTask:
    """Publish one pending chapter task after checking edit access."""
    statement = (
        select(MemoryChapterTaskModel, Chapter.chapter_num, MemoryJobModel.job_params)
        .join(MemoryJobModel, MemoryJobModel.memory_job_id == MemoryChapterTaskModel.memory_job_id)
        .join(MemoryGroup, MemoryGroup.memory_group_id == MemoryJobModel.memory_group_id)
        .join(Chapter, Chapter.chapter_id == MemoryChapterTaskModel.chapter_id)
        .where(
            MemoryChapterTaskModel.memory_job_id == memory_job_id,
            MemoryChapterTaskModel.chapter_id == chapter_id,
            MemoryChapterTaskModel.stage_num == stage_num,
        )
    )
    statement = memory_group_mod_access_select(statement, user, edit_only=True)
    try:
        task, chapter_num, job_params = (await db.execute(statement)).one()
    except NoResultFound as exc:
        raise MemoryChapterTaskNotFoundException(
            f"Memory task for job {memory_job_id} and chapter {chapter_id} not found or not accessible."
        ) from exc

    if task.task_status != JobStatus.PENDING:
        raise MemoryChapterTaskStateException(f"Memory task for chapter {chapter_id} is not pending.")
    schedule = get_schedule(job_params_adapter.validate_python(job_params))
    if await db.scalar(select(schedule.unfinished_prerequisites(memory_job_id, chapter_id, stage_num))):
        raise MemoryChapterTaskStateException("Complete earlier stages of this job first.")
    await dispatcher.aenqueue_task(memory_job_id, chapter_id, stage_num)
    return schemas.MemoryChapterTask(
        memory_job_id=task.memory_job_id,
        chapter_id=task.chapter_id,
        chapter_num=chapter_num,
        stage_num=task.stage_num,
        task_status=task.task_status,
        attempt_count=task.attempt_count,
        created_at=task.created_at,
        updated_at=task.updated_at,
    )


async def retry_task(
    db: AsyncSession,
    user: User,
    dispatcher: MemoryAgentDispatcher,
    memory_job_id: UUID,
    chapter_id: UUID,
    stage_num: int = 0,
) -> schemas.MemoryChapterTask:
    """Reset one failed task to pending and publish it again."""
    statement = (
        select(MemoryChapterTaskModel.memory_job_id)
        .join(MemoryJobModel, MemoryJobModel.memory_job_id == MemoryChapterTaskModel.memory_job_id)
        .join(MemoryGroup, MemoryGroup.memory_group_id == MemoryJobModel.memory_group_id)
        .where(
            MemoryChapterTaskModel.memory_job_id == memory_job_id,
            MemoryChapterTaskModel.chapter_id == chapter_id,
            MemoryChapterTaskModel.stage_num == stage_num,
        )
    )
    statement = memory_group_mod_access_select(statement, user, edit_only=True)
    try:
        (await db.execute(statement)).scalar_one()
    except NoResultFound as exc:
        raise MemoryChapterTaskNotFoundException(
            f"Memory task for job {memory_job_id} and chapter {chapter_id} not found or not accessible."
        ) from exc

    if not await reset_failed_task(db, memory_job_id, chapter_id, stage_num):
        raise MemoryChapterTaskStateException(f"Memory task for chapter {chapter_id} is not failed.")

    try:
        await dispatcher.aenqueue_task(memory_job_id, chapter_id, stage_num)
    except MemoryAgentEnqueueFailedException:
        await db.execute(
            update(MemoryChapterTaskModel)
            .where(
                MemoryChapterTaskModel.memory_job_id == memory_job_id,
                MemoryChapterTaskModel.chapter_id == chapter_id,
                MemoryChapterTaskModel.stage_num == stage_num,
                MemoryChapterTaskModel.task_status == JobStatus.PENDING,
            )
            .values(task_status=JobStatus.FAILED)
        )
        await db.commit()
        raise
    return await query_task(db, user, memory_job_id, chapter_id, stage_num)


async def retry_failed_tasks(
    db: AsyncSession,
    user: User,
    dispatcher: MemoryAgentDispatcher,
    memory_job_id: UUID,
) -> schemas.MemoryJob:
    """Reset all failed tasks on an unclaimed or expired job to pending and publish it."""
    statement = (
        select(
            MemoryJobModel.memory_job_id,
            func.coalesce(MemoryJobModel.claim_expires_at >= func.now(), False),
        )
        .join(MemoryGroup, MemoryGroup.memory_group_id == MemoryJobModel.memory_group_id)
        .where(MemoryJobModel.memory_job_id == memory_job_id)
    )
    statement = memory_group_mod_access_select(statement, user, edit_only=True)
    try:
        _, is_claimed = (await db.execute(statement)).one()
    except NoResultFound as exc:
        raise MemoryJobNotFoundException(f"Memory job {memory_job_id} not found or not accessible.") from exc

    if is_claimed:
        raise MemoryJobStateException(f"Memory job {memory_job_id} is currently claimed.")

    reset_keys = await reset_failed_tasks(db, memory_job_id)
    if not reset_keys:
        still_claimed = await db.scalar(
            select(func.coalesce(MemoryJobModel.claim_expires_at >= func.now(), False)).where(
                MemoryJobModel.memory_job_id == memory_job_id
            )
        )
        if still_claimed:
            raise MemoryJobStateException(f"Memory job {memory_job_id} is currently claimed.")
        raise MemoryJobStateException("Memory job has no failed tasks to retry.")

    try:
        await dispatcher.aenqueue_job(memory_job_id)
    except MemoryAgentEnqueueFailedException:
        await db.execute(
            update(MemoryChapterTaskModel)
            .where(
                MemoryChapterTaskModel.memory_job_id == memory_job_id,
                tuple_(MemoryChapterTaskModel.chapter_id, MemoryChapterTaskModel.stage_num).in_(reset_keys),
                MemoryChapterTaskModel.task_status == JobStatus.PENDING,
            )
            .values(task_status=JobStatus.FAILED)
        )
        await db.commit()
        raise
    return await query_job(db, user, memory_job_id)


async def abort_job(db: AsyncSession, user: User, memory_job_id: UUID) -> schemas.MemoryJob:
    """Fail active tasks and clear the claim on an accessible memory job."""
    statement = (
        select(MemoryJobModel.memory_job_id)
        .join(MemoryGroup, MemoryGroup.memory_group_id == MemoryJobModel.memory_group_id)
        .where(MemoryJobModel.memory_job_id == memory_job_id)
    )
    statement = memory_group_mod_access_select(statement, user, edit_only=True)
    try:
        (await db.execute(statement)).scalar_one()
    except NoResultFound as exc:
        raise MemoryJobNotFoundException(f"Memory job {memory_job_id} not found or not accessible.") from exc

    if not await abort_job_claim(db, memory_job_id):
        raise MemoryJobNotFoundException(f"Memory job {memory_job_id} no longer exists.")
    return await query_job(db, user, memory_job_id)


async def delete_task(db: AsyncSession, user: User, memory_job_id: UUID, chapter_id: UUID, stage_num: int = 0) -> None:
    """Delete a non-processing chapter task."""
    statement = (
        select(MemoryChapterTaskModel)
        .join(MemoryJobModel, MemoryJobModel.memory_job_id == MemoryChapterTaskModel.memory_job_id)
        .join(MemoryGroup, MemoryGroup.memory_group_id == MemoryJobModel.memory_group_id)
        .where(
            MemoryChapterTaskModel.memory_job_id == memory_job_id,
            MemoryChapterTaskModel.chapter_id == chapter_id,
            MemoryChapterTaskModel.stage_num == stage_num,
        )
    )
    statement = memory_group_mod_access_select(statement, user, edit_only=True)
    try:
        task = (await db.execute(statement)).scalar_one()
    except NoResultFound as exc:
        raise MemoryChapterTaskNotFoundException(
            f"Memory task for job {memory_job_id} and chapter {chapter_id} not found or not accessible."
        ) from exc

    if task.task_status == JobStatus.PROCESSING:
        raise MemoryChapterTaskStateException(f"Memory task for chapter {chapter_id} is processing.")
    deleted_chapter_id = await db.scalar(
        delete(MemoryChapterTaskModel)
        .where(
            MemoryChapterTaskModel.memory_job_id == memory_job_id,
            MemoryChapterTaskModel.chapter_id == chapter_id,
            MemoryChapterTaskModel.stage_num == stage_num,
            MemoryChapterTaskModel.task_status != JobStatus.PROCESSING,
        )
        .returning(MemoryChapterTaskModel.chapter_id)
    )
    if deleted_chapter_id is None:
        await db.rollback()
        raise MemoryChapterTaskStateException(f"Memory task for chapter {chapter_id} changed state.")
    await db.commit()


async def delete_job(db: AsyncSession, user: User, memory_job_id: UUID) -> None:
    """Delete an unclaimed or expired job and cascade its chapter tasks."""
    statement = (
        select(MemoryJobModel.memory_job_id)
        .join(MemoryGroup, MemoryGroup.memory_group_id == MemoryJobModel.memory_group_id)
        .where(MemoryJobModel.memory_job_id == memory_job_id)
    )
    statement = memory_group_mod_access_select(statement, user, edit_only=True)
    try:
        (await db.execute(statement)).scalar_one()
    except NoResultFound as exc:
        raise MemoryJobNotFoundException(f"Memory job {memory_job_id} not found or not accessible.") from exc

    deleted_job_id = await db.scalar(
        delete(MemoryJobModel)
        .where(
            MemoryJobModel.memory_job_id == memory_job_id,
            or_(
                MemoryJobModel.claim_token.is_(None),
                MemoryJobModel.claim_expires_at < func.now(),
            ),
        )
        .returning(MemoryJobModel.memory_job_id)
    )
    if deleted_job_id is None:
        await db.rollback()
        raise MemoryJobStateException(f"Memory job {memory_job_id} is currently claimed.")
    await db.commit()
