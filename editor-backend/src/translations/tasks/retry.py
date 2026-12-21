"""Guarded database retry transitions delegated to per-action retry planners."""

from dataclasses import dataclass
from datetime import timedelta
from itertools import groupby
from uuid import UUID

from pydantic import TypeAdapter
from sqlalchemy import DateTime, and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.translations.actions.actions import ActionStep
from src.translations.actions.registry import plan_retry, resume_step
from src.translations.models import TranslationStage, TranslationTask
from src.translations.types import ActionName
from src.translations.types import TranslationTaskStatus as State

CANCELLED_ERROR = "Cancelled by user"


@dataclass(frozen=True)
class RetryDispatch:
    task_id: UUID
    batch_id: UUID
    step: ActionStep
    delay: timedelta | None


async def retry_failed_tasks(
    db: AsyncSession,
    job_id: UUID,
    *,
    batch_id: UUID | None = None,
) -> list[RetryDispatch]:
    task_col = TranslationTask
    live = and_(task_col.claim_token.is_not(None), task_col.claim_expires_at > func.clock_timestamp())
    scope = [TranslationStage.job_id == job_id, task_col.status != State.COMPLETE]
    if batch_id is not None:
        scope.append(task_col.batch_id == batch_id)

    rows = (
        await db.execute(
            select(task_col, TranslationStage.action, live.label("is_live"))
            .join(TranslationStage, TranslationStage.stage_id == task_col.stage_id)
            .where(*scope)
            .order_by(task_col.batch_id, TranslationStage.stage_num)
            .execution_options(populate_existing=True)
        )
    ).all()

    action_adapter = TypeAdapter(ActionName)
    dispatches: list[RetryDispatch] = []
    later_failed_ids: list[UUID] = []

    for _, group in groupby(rows, key=lambda row: row[0].batch_id):
        batch_entries = list(group)
        if any(is_live for _, _, is_live in batch_entries):
            continue
        if not any(task_row.failed_at is not None for task_row, _, _ in batch_entries):
            continue

        first, first_action_name, _ = batch_entries[0]
        action = action_adapter.validate_python(first_action_name)
        plan = plan_retry(action, first)
        step = resume_step(action, plan.status)
        if step is None:
            continue

        clear_next_poll = plan.clear_next_poll or plan.status != first.status
        poll_in = task_col.next_poll_at - func.clock_timestamp(type_=DateTime(timezone=True))
        updated = (
            await db.execute(
                update(task_col)
                .where(
                    task_col.task_id == first.task_id,
                    task_col.status == first.status,
                    task_col.claim_token.is_not_distinct_from(first.claim_token),
                    task_col.claim_expires_at.is_not_distinct_from(first.claim_expires_at),
                    task_col.failed_at.is_not_distinct_from(first.failed_at),
                    task_col.next_poll_at.is_not_distinct_from(first.next_poll_at),
                    or_(task_col.claim_token.is_(None), task_col.claim_expires_at <= func.clock_timestamp()),
                )
                .values(
                    status=plan.status,
                    failed_at=None,
                    error=None,
                    claim_token=None,
                    claim_expires_at=None,
                    next_poll_at=None if clear_next_poll else first.next_poll_at,
                    request_file_id=None if plan.clear_request_file else first.request_file_id,
                    output_file_id=None if plan.clear_output_file else first.output_file_id,
                    provider_batch_id=None if plan.clear_provider_batch else first.provider_batch_id,
                    provider_output_id=None if plan.clear_provider_output else first.provider_output_id,
                )
                .returning(task_col.task_id, task_col.batch_id, poll_in.label("poll_in"))
                .execution_options(synchronize_session=False)
            )
        ).one_or_none()
        if updated is None:
            continue

        later_failed_ids.extend(
            task_row.task_id for task_row, _, _ in batch_entries[1:] if task_row.failed_at is not None
        )
        dispatches.append(
            RetryDispatch(
                task_id=updated.task_id,
                batch_id=updated.batch_id,
                step=step,
                delay=updated.poll_in,
            )
        )

    if later_failed_ids:
        await db.execute(
            update(task_col)
            .where(
                task_col.task_id.in_(later_failed_ids),
                task_col.status != State.COMPLETE,
                or_(task_col.claim_token.is_(None), task_col.claim_expires_at <= func.clock_timestamp()),
            )
            .values(failed_at=None, error=None, claim_token=None, claim_expires_at=None)
            .execution_options(synchronize_session=False)
        )

    return dispatches
