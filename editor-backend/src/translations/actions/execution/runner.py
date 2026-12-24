import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Literal

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased

from src.logging_config import set_span_attributes, span
from src.translations.actions.actions import (
    ActionCallback,
    ActionTaskContext,
    StepDecision,
    StepSoftFail,
    TaskSnapshot,
)
from src.translations.models import TranslationStage, TranslationTask, TranslationTaskAttempt
from src.translations.tasks.claims import claim_task, fail_claim, finish_claim, soft_fail_claim
from src.translations.types import TranslationTaskStatus

type StepOutcome = Literal["unclaimed", "advanced", "pending", "soft_failed"]
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TaskFailureArchive:
    attempt_id: uuid.UUID
    request_file_id: uuid.UUID | None
    attempt_output_file_id: uuid.UUID | None
    error_file_id: uuid.UUID | None
    provider_batch_id: str | None
    provider_output_id: str | None
    error: str


class ArchiveFailureError(Exception):
    def __init__(
        self,
        cause: Exception,
        archive: TaskFailureArchive,
        *,
        # TODO(#222): Remove once collect -> finalize separates provider ingestion from local staging.
        on_archive: Callable[[AsyncSession], Awaitable[None]] | None = None,
    ) -> None:
        super().__init__(str(cause))
        self.cause = cause
        self.archive = archive
        self.on_archive = on_archive


async def run_claimed_step(
    session_factory: async_sessionmaker[AsyncSession],
    task_id: uuid.UUID,
    f: ActionCallback[StepDecision],
    *,
    expect: TranslationTaskStatus,
    during: TranslationTaskStatus,
    finish: TranslationTaskStatus,
    duration: timedelta,
    interval_seconds: int,
    step_name: str | None = None,
    soft_fail: TranslationTaskStatus | None = None,
) -> StepOutcome:
    token = uuid.uuid4()
    async with session_factory.begin() as session:
        if not await claim_task(session, task_id, token, expect=expect, during=during, duration=duration):
            return "unclaimed"

    try:
        async with session_factory() as session:
            row = (
                await session.execute(
                    select(
                        TranslationTask.task_id,
                        TranslationTask.stage_id,
                        TranslationTask.batch_id,
                        TranslationTask.output_file_id,
                        TranslationStage.job_id,
                        TranslationStage.stage_num,
                        TranslationStage.action,
                        TranslationStage.config,
                    )
                    .join(TranslationStage, TranslationTask.stage_id == TranslationStage.stage_id)
                    .where(TranslationTask.task_id == task_id)
                )
            ).one()
            await session.commit()
    except Exception as error:
        logger.exception("Translation step failed task_id=%s during=%s", task_id, during.value)
        async with session_factory.begin() as session:
            await fail_claim(session, task_id, token, during=during, error=str(error))
        raise

    snapshot = TaskSnapshot(*row[:4])
    job_id, stage_num, action, stage_config = row[4:]
    model = stage_config.get("model") if isinstance(stage_config, dict) else None

    with span(
        "translation.step",
        job_id=job_id,
        batch_id=snapshot.batch_id,
        task_id=task_id,
        stage_num=stage_num,
        action=action,
        step_name=step_name or during.value,
        model=model,
    ) as step_span:
        try:
            async with session_factory() as session:
                decision = await f(ActionTaskContext(db=session, task=snapshot))
                match decision:
                    case StepSoftFail(error=soft_error):
                        if soft_fail is None:
                            raise RuntimeError(
                                f"Step {step_name or during.value!r} soft-failed without a soft_fail status"
                            )
                        await soft_fail_claim(
                            session,
                            task_id,
                            token,
                            during=during,
                            finish=soft_fail,
                            error=soft_error,
                        )
                        await session.commit()
                        set_span_attributes(step_span, outcome="soft_failed", next_status=soft_fail.value)
                        logger.warning(
                            "Translation step soft-failed task_id=%s during=%s next_status=%s error=%s",
                            task_id,
                            during.value,
                            soft_fail.value,
                            soft_error,
                        )
                        return "soft_failed"
                    case "advance":
                        await finish_claim(
                            session,
                            task_id,
                            token,
                            during=during,
                            finish=finish,
                            poll_interval=None,
                        )
                        await session.commit()
                        outcome: StepOutcome = "advanced"
                    case "pending":
                        await finish_claim(
                            session,
                            task_id,
                            token,
                            during=during,
                            finish=expect,
                            poll_interval=timedelta(seconds=interval_seconds),
                        )
                        await session.commit()
                        outcome = "pending"
        except ArchiveFailureError as archived_error:
            archive = archived_error.archive
            set_span_attributes(
                step_span,
                outcome="failed",
                request_file_id=archive.request_file_id,
                attempt_output_file_id=archive.attempt_output_file_id,
                error_file_id=archive.error_file_id,
                provider_batch_id=archive.provider_batch_id,
                provider_output_id=archive.provider_output_id,
            )
            logger.exception("Translation step failed task_id=%s during=%s", task_id, during.value)
            async with session_factory.begin() as session:
                if await fail_claim(session, task_id, token, during=during, error=str(archived_error.cause)):
                    await session.execute(
                        update(TranslationTaskAttempt)
                        .where(TranslationTaskAttempt.attempt_id == archive.attempt_id)
                        .values(
                            attempt_output_file_id=archive.attempt_output_file_id,
                            error_file_id=archive.error_file_id,
                            error=archive.error,
                        )
                    )
                    if archived_error.on_archive is not None:
                        await archived_error.on_archive(session)
            raise archived_error.cause from None
        except Exception as error:
            set_span_attributes(step_span, outcome="failed")
            logger.exception("Translation step failed task_id=%s during=%s", task_id, during.value)
            async with session_factory.begin() as session:
                await fail_claim(session, task_id, token, during=during, error=str(error))
            raise
        set_span_attributes(step_span, outcome=outcome)
        return outcome


async def ready_next_task(
    session_factory: async_sessionmaker[AsyncSession], task_id: uuid.UUID
) -> tuple[uuid.UUID, str] | None:
    async with session_factory.begin() as session:
        cur_task_q = (
            select(TranslationTask.batch_id, TranslationStage.job_id, TranslationStage.stage_num)
            .where(
                TranslationTask.task_id == task_id,
                TranslationTask.status == TranslationTaskStatus.COMPLETE,
                TranslationTask.failed_at.is_(None),
            )
            .join(TranslationStage, TranslationTask.stage_id == TranslationStage.stage_id)
            .subquery()
        )
        tsa = aliased(TranslationStage)
        tta = aliased(TranslationTask)
        next_task = (
            await session.execute(
                select(tta.task_id, tsa.action)
                .select_from(cur_task_q)
                .join(tsa, (tsa.job_id == cur_task_q.c.job_id) & (tsa.stage_num == cur_task_q.c.stage_num + 1))
                .join(tta, (tta.batch_id == cur_task_q.c.batch_id) & (tta.stage_id == tsa.stage_id))
            )
        ).one_or_none()
        if next_task is None:
            return None
        next_task_id, next_action = next_task
        ready_task_id = await session.scalar(
            update(TranslationTask)
            .where(
                TranslationTask.task_id == next_task_id,
                TranslationTask.status.in_((TranslationTaskStatus.WAITING, TranslationTaskStatus.READY)),
                TranslationTask.failed_at.is_(None),
                TranslationTask.claim_token.is_(None),
            )
            .values(status=TranslationTaskStatus.READY)
            .returning(TranslationTask.task_id)
        )
        if ready_task_id is None:
            return None
    return next_task_id, next_action
