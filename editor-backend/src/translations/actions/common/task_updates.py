from functools import wraps

from sqlalchemy import update

from src.translations.actions.actions import UNSET, ActionCallback, ActionTaskContext, TaskUpdate
from src.translations.models import TranslationTask


async def write_task_update(context: ActionTaskContext, patch: TaskUpdate) -> None:
    if patch.output_file_id is UNSET:
        return
    await context.db.execute(
        update(TranslationTask)
        .where(TranslationTask.task_id == context.task.task_id)
        .values(output_file_id=patch.output_file_id)
    )


def apply_task_update(fn: ActionCallback[TaskUpdate]) -> ActionCallback[None]:
    @wraps(fn)
    async def wrapped(context: ActionTaskContext) -> None:
        await write_task_update(context, await fn(context))

    return wrapped
