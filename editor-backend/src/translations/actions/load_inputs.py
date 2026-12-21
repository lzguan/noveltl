from src.files.dependencies import get_async_object_store
from src.translations.actions.actions import (
    ActionStepSpec,
    ActionTaskContext,
    FinalStepSpec,
    RetryPlan,
    TaskUpdate,
    register_steps,
)
from src.translations.actions.common.files import store_lines
from src.translations.actions.common.inputs import iter_initial_records, stage_types
from src.translations.actions.common.outputs import output_records
from src.translations.actions.common.task_updates import apply_task_update
from src.translations.actions.configs import LoadInputsConfig
from src.translations.actions.execution.taskiq_actions import TaskiqActionCallbacks
from src.translations.actions.registry import ACTION_CALLBACKS
from src.translations.broker import broker, schedule_source
from src.translations.jsonl import encode_translation_record
from src.translations.models import TranslationStage, TranslationTask
from src.translations.task_names import LOAD_INPUTS_LOAD
from src.translations.types import TranslationTaskStatus

_LEASE_SECONDS = 300


@apply_task_update
async def load(context: ActionTaskContext) -> TaskUpdate:
    stage = await context.db.get(TranslationStage, context.task.stage_id)
    if stage is None or stage.action != "load_inputs":
        raise ValueError("Input loading requires a load_inputs stage")
    store = get_async_object_store()
    loaded = iter_initial_records(context, stage, LoadInputsConfig.model_validate(stage.config).inputs)
    output = output_records(context, store, stage, loaded, await stage_types(context.db, stage))
    output_file_id = await store_lines(context, store, (encode_translation_record(record) async for record in output))
    return TaskUpdate(output_file_id=output_file_id)


def plan_retry(task: TranslationTask) -> RetryPlan:
    if task.status == TranslationTaskStatus.COMPLETE:
        raise ValueError("Cannot retry a completed task")
    return RetryPlan(status=TranslationTaskStatus.READY, clear_output_file=True, clear_next_poll=True)


STEPS: tuple[ActionStepSpec, ...] = (
    FinalStepSpec(
        load,
        step_name=LOAD_INPUTS_LOAD,
        expect=TranslationTaskStatus.READY,
        during=TranslationTaskStatus.FINALIZING,
        lease_seconds=_LEASE_SECONDS,
    ),
)

callbacks = TaskiqActionCallbacks(broker, schedule_source, ACTION_CALLBACKS)
register_steps(callbacks, STEPS, retry_planner=plan_retry)
