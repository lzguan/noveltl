import asyncio
import logging
import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping
from contextlib import aclosing
from dataclasses import dataclass
from datetime import timedelta

import httpx2
from pydantic_ai import AgentRunResult
from pydantic_ai.exceptions import (
    ModelConnectionError,
    ModelHTTPError,
    ModelQuotaExceededError,
    ModelRateLimitError,
    ModelRequestRejectedError,
    ModelRequestTimeout,
    ModelServerError,
    ModelUnavailableError,
    UnexpectedModelBehavior,
)
from pydantic_ai.tool_manager import ToolManager
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased

from src.jobs.heartbeat import with_heartbeat
from src.languages.models import Language
from src.memory.access import MemAccessContext
from src.memory.agent.capabilities.continuity import ContinuitySummaryOutput
from src.memory.agent.capabilities.conventions import ConventionsOutput
from src.memory.agent.capabilities.term_translation import TermTranslationOutput
from src.memory.agent.config import (
    RecordMemoriesStageConfig,
    StageConfig,
    SummarizeConventionsStageConfig,
    TranslateTermsStageConfig,
    job_params_adapter,
    resolve_stages,
)
from src.memory.agent.dependencies import MemAgentDeps
from src.memory.agent.stages.conventions import run_conventions_stage
from src.memory.agent.stages.recording import run_recording_stage
from src.memory.agent.stages.term_translation import run_term_translation_stage
from src.memory.agent.tasks.jobs import (
    claim_job,
    claim_next_task,
    claim_task,
    fail_task,
    refresh_job,
    release_job,
)
from src.memory.agent.tasks.schedule import TaskSchedule, get_schedule
from src.memory.exceptions import MemoryJobClaimLostException
from src.memory.models import MemoryChapterTask, MemoryGroup
from src.memory.shadow_models import MemoryWorkspace
from src.memory.types import JobStatus, StageName
from src.memory.workspaces import WorkspaceCommitUnknownError, discard_workspace, publish_workspace
from src.novels.models import Chapter, ChapterContent

logger = logging.getLogger(__name__)
DEFAULT_CLAIM_DURATION = timedelta(minutes=5)
DEFAULT_HEARTBEAT_INTERVAL = timedelta(minutes=1)
DEFAULT_MAX_TASK_RETRIES = 3
DEFAULT_RETRY_BASE_DELAY_SECONDS = 2.0
DEFAULT_RETRY_MAX_DELAY_SECONDS = 30.0

_RETRYABLE_TASK_ERRORS: tuple[type[Exception], ...] = (
    ModelRateLimitError,
    ModelServerError,
    ModelUnavailableError,
    ModelConnectionError,
    ModelRequestTimeout,
    UnexpectedModelBehavior,
    httpx2.TransportError,
    httpx2.TimeoutException,
    TimeoutError,
    ConnectionError,
)
_NON_RETRYABLE_TASK_ERRORS: tuple[type[Exception], ...] = (
    ModelRequestRejectedError,
    ModelQuotaExceededError,
)


def _is_retryable_task_error(exc: Exception) -> bool:
    if isinstance(exc, _NON_RETRYABLE_TASK_ERRORS):
        return False
    if isinstance(exc, _RETRYABLE_TASK_ERRORS):
        return True
    if isinstance(exc, ModelHTTPError):
        return exc.status_code in {408, 409, 429} or exc.status_code >= 500
    return False


def _retry_delay_seconds(attempt: int, exc: Exception, base_delay: float) -> float:
    if base_delay <= 0:
        return 0.0
    delay = min(base_delay * (2 ** (attempt - 1)), DEFAULT_RETRY_MAX_DELAY_SECONDS)
    if isinstance(exc, ModelHTTPError) and exc.retry_after is not None and exc.retry_after > 0:
        delay = min(max(delay, exc.retry_after), DEFAULT_RETRY_MAX_DELAY_SECONDS)
    return delay


async def _mark_task_failed(
    session_factory: async_sessionmaker[AsyncSession],
    task: ClaimedTask,
    claim_token: uuid.UUID,
) -> None:
    logger.exception(
        "Memory task failed job_id=%s chapter_id=%s stage_num=%s",
        task.memory_job_id,
        task.chapter_id,
        task.stage_num,
    )
    try:
        async with session_factory() as db:
            released = await fail_task(db, task.memory_job_id, task.chapter_id, claim_token, task.stage_num)
        if not released:
            logger.warning(
                "Could not mark memory task failed after losing its claim job_id=%s chapter_id=%s stage_num=%s",
                task.memory_job_id,
                task.chapter_id,
                task.stage_num,
            )
    except Exception:
        logger.exception(
            "Could not mark memory task failed job_id=%s chapter_id=%s stage_num=%s",
            task.memory_job_id,
            task.chapter_id,
            task.stage_num,
        )


@dataclass(frozen=True)
class ClaimedTask:
    memory_job_id: uuid.UUID
    chapter_id: uuid.UUID
    stage_num: int = 0


@dataclass(frozen=True)
class CompletedMemoryTask:
    memory_job_id: uuid.UUID
    memory_group_id: uuid.UUID
    chapter_id: uuid.UUID
    chapter_content_id: uuid.UUID
    chapter_num: int
    result: (
        AgentRunResult[str | ContinuitySummaryOutput]
        | AgentRunResult[ConventionsOutput]
        | AgentRunResult[TermTranslationOutput]
        | None
    )
    workspace_id: uuid.UUID
    stage_num: int = 0
    stage_name: StageName = "record_memories"


async def aiterate_tasks(
    session_factory: async_sessionmaker[AsyncSession],
    claim_token: uuid.UUID,
    claim_next_task: Callable[[AsyncSession, uuid.UUID], Awaitable[MemoryChapterTask | None]],
) -> AsyncGenerator[ClaimedTask]:
    """
    Iterate over tasks, claiming each one.
    Caller should release task.
    """
    while True:
        async with session_factory() as db:
            task = await claim_next_task(db, claim_token)
            if task is None:
                return
            claimed_task = ClaimedTask(task.memory_job_id, task.chapter_id, task.stage_num)
        yield claimed_task


async def arun_tasks[T: CompletedMemoryTask](
    session_factory: async_sessionmaker[AsyncSession],
    claim_token: uuid.UUID,
    claim_next_task: Callable[[AsyncSession, uuid.UUID], Awaitable[MemoryChapterTask | None]],
    process_task: Callable[[ClaimedTask], Awaitable[T]],
    *,
    max_retries: int = DEFAULT_MAX_TASK_RETRIES,
    retry_base_delay: float = DEFAULT_RETRY_BASE_DELAY_SECONDS,
    before_retry: Callable[[ClaimedTask], Awaitable[None]] | None = None,
) -> AsyncGenerator[T]:
    """
    Pseudocode:

    For each task:
        Process task (retrying transient LLM/network errors up to max_retries)
        On failure, release with failure
        On success, release with success
    """
    if max_retries < 0:
        raise ValueError("max_retries must be non-negative")

    async for task in aiterate_tasks(session_factory, claim_token, claim_next_task):
        attempt = 0
        while True:
            try:
                result = await process_task(task)
                break
            except MemoryJobClaimLostException:
                raise
            except Exception as exc:
                if attempt >= max_retries or not _is_retryable_task_error(exc):
                    await _mark_task_failed(session_factory, task, claim_token)
                    raise
                attempt += 1
                delay = _retry_delay_seconds(attempt, exc, retry_base_delay)
                logger.warning(
                    "Transient memory task error (attempt %s/%s, retrying in %.1fs) job_id=%s chapter_id=%s stage_num=%s: %s",
                    attempt,
                    max_retries + 1,
                    delay,
                    task.memory_job_id,
                    task.chapter_id,
                    task.stage_num,
                    exc,
                )
                if before_retry is not None:
                    await before_retry(task)
                if delay > 0:
                    await asyncio.sleep(delay)
                    if before_retry is not None:
                        await before_retry(task)
        try:
            await _complete_workspace_task(session_factory, task, result, claim_token)
        except MemoryJobClaimLostException:
            raise
        except Exception:
            await _mark_task_failed(session_factory, task, claim_token)
            raise
        yield result


async def _run_single_task(
    session_factory: async_sessionmaker[AsyncSession],
    stages: Mapping[int, StageConfig],
    memory_group_id: uuid.UUID,
    task: ClaimedTask,
    lang_name: str,
) -> CompletedMemoryTask:
    # fetch chapter content and language
    cc_alias = aliased(ChapterContent)
    q = (
        select(
            ChapterContent.chapter_content_id,
            ChapterContent.chapter_content_text,
            Chapter.chapter_num,
            Chapter.chapter_title,
        )
        .select_from(Chapter)
        .where(Chapter.chapter_id == task.chapter_id)
        .join(ChapterContent, Chapter.chapter_id == ChapterContent.chapter_id)
        .where(
            ChapterContent.chapter_content_version
            == select(cc_alias.chapter_content_version)
            .where(cc_alias.chapter_id == Chapter.chapter_id)
            .order_by(cc_alias.chapter_content_version.desc())
            .limit(1)
            .scalar_subquery()
        )
    )
    async with session_factory.begin() as db:
        ccid, cctext, cnum, ctitle = (await db.execute(q)).one()
        workspace = MemoryWorkspace(
            memory_job_id=task.memory_job_id, chapter_id=task.chapter_id, stage_num=task.stage_num
        )
        db.add(workspace)
        await db.flush()
        workspace_id = workspace.workspace_id
    stage = stages[task.stage_num]
    logger.info(
        "Memory task started job_id=%s ch=%s stage=%s:%s model=%s",
        task.memory_job_id,
        cnum,
        task.stage_num,
        stage.stage_name,
        stage.model_name,
    )
    context = MemAccessContext(memory_group_id, task.chapter_id, ccid, workspace_id)
    try:
        async with session_factory() as db:
            deps = MemAgentDeps(db, context)
            # Every tool in a run shares deps.db, which cannot serve concurrent operations.
            with ToolManager.parallel_execution_mode("sequential"):
                match stage:
                    case RecordMemoriesStageConfig():
                        result = await run_recording_stage(deps, cctext, cnum, lang_name, stage, chapter_title=ctitle)
                    case SummarizeConventionsStageConfig():
                        result = await run_conventions_stage(deps, cnum, lang_name, stage)
                    case TranslateTermsStageConfig():
                        result = await run_term_translation_stage(
                            deps, cctext, cnum, lang_name, stage, chapter_title=ctitle
                        )
            await db.commit()
        return CompletedMemoryTask(
            memory_job_id=task.memory_job_id,
            memory_group_id=memory_group_id,
            chapter_id=task.chapter_id,
            chapter_content_id=ccid,
            chapter_num=cnum,
            result=result,
            stage_num=task.stage_num,
            stage_name=stage.stage_name,
            workspace_id=workspace_id,
        )
    except BaseException:
        await _cleanup_workspace(session_factory, workspace_id)
        raise


async def _cleanup_workspace(session_factory: async_sessionmaker[AsyncSession], workspace_id: uuid.UUID) -> None:
    try:
        async with session_factory.begin() as db:
            await discard_workspace(db, workspace_id)
    except Exception:
        logger.exception("Could not clean up memory workspace workspace_id=%s", workspace_id)


async def _complete_workspace_task(
    session_factory: async_sessionmaker[AsyncSession],
    task: ClaimedTask,
    result: CompletedMemoryTask,
    claim_token: uuid.UUID,
) -> None:
    workspace_id = result.workspace_id
    try:
        async with session_factory() as db:
            await publish_workspace(
                db,
                workspace_id,
                claim_token,
            )
    except WorkspaceCommitUnknownError:
        async with session_factory() as verification:
            status = await verification.scalar(
                select(MemoryChapterTask.task_status).where(
                    MemoryChapterTask.memory_job_id == task.memory_job_id,
                    MemoryChapterTask.chapter_id == task.chapter_id,
                    MemoryChapterTask.stage_num == task.stage_num,
                )
            )
        if status == JobStatus.COMPLETED:
            await _cleanup_workspace(session_factory, workspace_id)
            return
        await _cleanup_workspace(session_factory, workspace_id)
        raise
    except BaseException:
        await _cleanup_workspace(session_factory, workspace_id)
        raise
    await _cleanup_workspace(session_factory, workspace_id)


async def run_tasks(
    session_factory: async_sessionmaker[AsyncSession],
    memory_job_id: uuid.UUID,
    claim_next_task: Callable[[AsyncSession, uuid.UUID, TaskSchedule], Awaitable[MemoryChapterTask | None]],
    *,
    claim_duration: timedelta = DEFAULT_CLAIM_DURATION,
    heartbeat_interval: timedelta = DEFAULT_HEARTBEAT_INTERVAL,
    max_retries: int = DEFAULT_MAX_TASK_RETRIES,
    retry_base_delay: float = DEFAULT_RETRY_BASE_DELAY_SECONDS,
) -> AsyncGenerator[CompletedMemoryTask]:
    """
    Claim a memory job and run tasks supplied by ``claim_next_task`` under the job's schedule.

    Pseudocode:

    Claim job and copy its configuration
    Fetch the memory group's language
    For each claimed task:
        Run and finalize the task
        Yield the agent result
    Release the job claim
    """
    claim_token = uuid.uuid4()
    owns_claim = False

    async def _renew_claim() -> bool:
        async with session_factory() as db:
            return await refresh_job(db, memory_job_id, claim_token, claim_duration)

    def _claim_lost_error() -> MemoryJobClaimLostException:
        logger.warning("Lost memory job claim during heartbeat job_id=%s claim_token=%s", memory_job_id, claim_token)
        return MemoryJobClaimLostException(f"Lost claim while refreshing memory job {memory_job_id}")

    async def _ensure_claim_alive(_task: ClaimedTask) -> None:
        if not await _renew_claim():
            raise MemoryJobClaimLostException(f"Lost claim while refreshing memory job {memory_job_id}")

    try:
        async with session_factory() as db:
            job = await claim_job(db, memory_job_id, claim_token, claim_duration)
            if job is None:
                logger.info("Memory job not claimed (already claimed or no pending tasks) job_id=%s", memory_job_id)
                return
            owns_claim = True
            memory_group_id = job.memory_group_id
            params = job_params_adapter.validate_python(job.job_params)
            stages = dict(enumerate(resolve_stages(params)))
            schedule = get_schedule(params)
            lang_name = await db.scalar(
                select(Language.language_name)
                .select_from(MemoryGroup)
                .join(Language, Language.language_code == MemoryGroup.memory_language)
                .where(MemoryGroup.memory_group_id == memory_group_id)
            )
            if lang_name is None:
                raise RuntimeError(f"Memory group {memory_group_id} has no configured language")

        logger.info(
            "Memory job claimed job_id=%s memory_group_id=%s stages=%s",
            memory_job_id,
            memory_group_id,
            [stage.stage_name for stage in stages.values()],
        )

        @with_heartbeat(
            renew=_renew_claim,
            interval=heartbeat_interval,
            on_lost=_claim_lost_error,
        )
        async def _run_task(task: ClaimedTask) -> CompletedMemoryTask:
            return await _run_single_task(session_factory, stages, memory_group_id, task, lang_name)

        async for completed_task in arun_tasks(
            session_factory,
            claim_token,
            lambda db, token: claim_next_task(db, token, schedule),
            _run_task,
            max_retries=max_retries,
            retry_base_delay=retry_base_delay,
            before_retry=_ensure_claim_alive,
        ):
            async with session_factory() as db:
                if not await refresh_job(db, memory_job_id, claim_token, claim_duration):
                    raise MemoryJobClaimLostException(f"Lost claim while refreshing memory job {memory_job_id}")
            yield completed_task
    finally:
        if owns_claim:
            async with session_factory() as db:
                if not await release_job(db, memory_job_id, claim_token):
                    logger.warning(
                        "Could not release memory job claim job_id=%s claim_token=%s",
                        memory_job_id,
                        claim_token,
                    )


async def run_one_task(
    session_factory: async_sessionmaker[AsyncSession],
    memory_job_id: uuid.UUID,
    chapter_id: uuid.UUID,
    stage_num: int = 0,
    *,
    claim_duration: timedelta = DEFAULT_CLAIM_DURATION,
    heartbeat_interval: timedelta = DEFAULT_HEARTBEAT_INTERVAL,
    max_retries: int = DEFAULT_MAX_TASK_RETRIES,
    retry_base_delay: float = DEFAULT_RETRY_BASE_DELAY_SECONDS,
) -> CompletedMemoryTask | None:
    """Run one pending chapter task, returning ``None`` when it cannot be claimed."""
    result = None
    async for task_result in run_tasks(
        session_factory,
        memory_job_id,
        lambda db, claim_token, schedule: claim_task(
            db, memory_job_id, chapter_id, claim_token, schedule, stage_num=stage_num
        ),
        claim_duration=claim_duration,
        heartbeat_interval=heartbeat_interval,
        max_retries=max_retries,
        retry_base_delay=retry_base_delay,
    ):
        result = task_result
    return result


async def run_all_tasks(
    session_factory: async_sessionmaker[AsyncSession],
    memory_job_id: uuid.UUID,
    *,
    claim_duration: timedelta = DEFAULT_CLAIM_DURATION,
    heartbeat_interval: timedelta = DEFAULT_HEARTBEAT_INTERVAL,
    max_retries: int = DEFAULT_MAX_TASK_RETRIES,
    retry_base_delay: float = DEFAULT_RETRY_BASE_DELAY_SECONDS,
) -> AsyncGenerator[CompletedMemoryTask]:
    """Run every pending chapter task in a job in chapter order."""
    async with aclosing(
        run_tasks(
            session_factory,
            memory_job_id,
            lambda db, claim_token, schedule: claim_next_task(db, memory_job_id, claim_token, schedule),
            claim_duration=claim_duration,
            heartbeat_interval=heartbeat_interval,
            max_retries=max_retries,
            retry_base_delay=retry_base_delay,
        )
    ) as tasks:
        async for result in tasks:
            yield result
