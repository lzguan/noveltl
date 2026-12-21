from functools import wraps

from sqlalchemy import update

from src.translations.actions.actions import UNSET, ActionCallback, ActionTaskContext, TaskUpdate
from src.translations.models import TranslationTask


async def write_task_update(context: ActionTaskContext, patch: TaskUpdate) -> None:
    values: dict[str, object] = {}
    if patch.request_file_id is not UNSET:
        values["request_file_id"] = patch.request_file_id
    if patch.output_file_id is not UNSET:
        values["output_file_id"] = patch.output_file_id
    if patch.provider_batch_id is not UNSET:
        values["provider_batch_id"] = patch.provider_batch_id
    if patch.provider_output_id is not UNSET:
        values["provider_output_id"] = patch.provider_output_id
    if not values:
        return
    await context.db.execute(
        update(TranslationTask).where(TranslationTask.task_id == context.task.task_id).values(**values)
    )


def apply_task_update(fn: ActionCallback[TaskUpdate]) -> ActionCallback[None]:
    @wraps(fn)
    async def wrapped(context: ActionTaskContext) -> None:
        await write_task_update(context, await fn(context))

    return wrapped
