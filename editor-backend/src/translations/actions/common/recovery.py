"""Shared retry planning and partial-failure recovery helpers for batch actions."""

from src.translations.actions.actions import RetryPlan
from src.translations.models import TranslationTask
from src.translations.tasks.retry import CANCELLED_ERROR
from src.translations.types import TranslationTaskStatus as State

_REBUILD_FROM_READY = RetryPlan(
    status=State.READY,
    clear_request_file=True,
    clear_output_file=True,
    clear_provider_batch=True,
    clear_provider_output=True,
    clear_next_poll=True,
)


def plan_batch_retry(task: TranslationTask) -> RetryPlan:
    status = task.status
    if status == State.COMPLETE:
        raise ValueError("Cannot retry a completed task")
    if status in (State.WAITING, State.READY, State.PREPARING):
        return _REBUILD_FROM_READY
    if status in (State.PREPARED, State.SUBMITTING):
        if task.request_file_id is None:
            return _REBUILD_FROM_READY
        return RetryPlan(
            status=State.PREPARED,
            clear_provider_batch=True,
            clear_provider_output=True,
            clear_next_poll=True,
        )
    if status == State.PROCESSING:
        if task.provider_batch_id is None:
            if task.request_file_id is None:
                return _REBUILD_FROM_READY
            return RetryPlan(status=State.PREPARED, clear_provider_output=True, clear_next_poll=True)
        if task.error == CANCELLED_ERROR:
            return RetryPlan(status=State.PROCESSING)
        return RetryPlan(status=State.RECOVERING, clear_next_poll=True)
    if status in (State.PROCESSED, State.FINALIZING):
        if task.provider_output_id is None:
            if task.provider_batch_id is not None:
                if task.error == CANCELLED_ERROR:
                    return RetryPlan(status=State.PROCESSING)
                return RetryPlan(status=State.RECOVERING, clear_next_poll=True)
            if task.request_file_id is not None:
                return RetryPlan(status=State.PREPARED, clear_next_poll=True)
            return _REBUILD_FROM_READY
        if task.error == CANCELLED_ERROR:
            return RetryPlan(status=State.PROCESSED, clear_next_poll=True)
        return RetryPlan(status=State.RECOVERING, clear_next_poll=True)
    if status == State.RECOVERING:
        return RetryPlan(status=State.RECOVERING, clear_next_poll=True)
    raise ValueError(f"Unsupported translation task status for retry: {status}")
