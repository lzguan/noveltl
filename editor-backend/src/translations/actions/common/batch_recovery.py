import logging
from collections.abc import AsyncIterator, Callable, Collection
from uuid import UUID

from src.files.async_storage import AsyncObjectStore
from src.translations.actions.actions import ActionTaskContext, RetryPlan
from src.translations.actions.common.batch_attempts import (
    create_batch_attempt,
    iter_attempt_records,
    load_task_attempts_with_outputs,
)
from src.translations.actions.common.files import store_lines
from src.translations.actions.common.inputs import batch_chapter_ids
from src.translations.models import TranslationStage, TranslationTask
from src.translations.types import TranslationTaskStatus as State

logger = logging.getLogger(__name__)


def plan_batch_retry(task: TranslationTask) -> RetryPlan:
    match task.status:
        case State.COMPLETE:
            raise ValueError("Cannot retry a completed task")
        case State.WAITING | State.READY | State.PREPARING:
            return RetryPlan(status=State.READY, clear_output_file=True, clear_next_poll=True)
        case State.PREPARED | State.SUBMITTING:
            return RetryPlan(status=State.PREPARED, clear_next_poll=True)
        case State.PROCESSING:
            return RetryPlan(status=State.PROCESSING)
        case State.PROCESSED | State.COLLECTING:
            return RetryPlan(status=State.PROCESSED, clear_next_poll=True)
        case State.COLLECTED | State.FINALIZING:
            return RetryPlan(status=State.COLLECTED, clear_next_poll=True)
        case State.RECOVERING:
            return RetryPlan(status=State.RECOVERING, clear_next_poll=True)


async def recover_batch_attempt(
    context: ActionTaskContext,
    *,
    stage: TranslationStage,
    store: AsyncObjectStore,
    build_requests: Callable[[Collection[UUID]], AsyncIterator[bytes]],
) -> None:
    expected_chapters = set(await batch_chapter_ids(context, stage))
    attempts = await load_task_attempts_with_outputs(context)
    completed_ids = {record.chapter_id async for record in iter_attempt_records(store, attempts)}
    remaining_ids = expected_chapters - completed_ids
    if not remaining_ids:
        logger.warning(
            "Recovery found all chapters already collected task_id=%s; rebuilding full batch",
            context.task.task_id,
        )
        completed_ids = set()
        remaining_ids = set(expected_chapters)

    new_request_file_id = await store_lines(context, store, build_requests(completed_ids))
    attempt_num = await create_batch_attempt(context.db, context.task.task_id, request_file_id=new_request_file_id)
    logger.info(
        "Batch recovery prepared retry task_id=%s attempt_num=%s remaining=%s",
        context.task.task_id,
        attempt_num,
        len(remaining_ids),
    )
