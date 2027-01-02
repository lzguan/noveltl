from dataclasses import dataclass

from src.files.async_storage import AsyncObjectStore
from src.lib.aiter import as_async_iter
from src.translations.actions.actions import ActionTaskContext, StepSoftFail, TaskUpdate
from src.translations.actions.common.batch_attempts import (
    iter_attempt_records,
    load_task_attempts_with_outputs,
)
from src.translations.actions.common.files import store_lines
from src.translations.actions.common.inputs import StageTypes
from src.translations.actions.common.outputs import output_records
from src.translations.actions.common.task_updates import write_task_update
from src.translations.jsonl import encode_translation_record
from src.translations.models import TranslationStage
from src.translations.records import TranslationRecord


@dataclass(frozen=True)
class FinalizeBatchResult:
    soft_fail: StepSoftFail | None
    records: list[TranslationRecord]


async def finalize_batch_attempt(
    context: ActionTaskContext,
    *,
    stage: TranslationStage,
    store: AsyncObjectStore,
    types: StageTypes,
) -> FinalizeBatchResult:
    attempts = await load_task_attempts_with_outputs(context)
    if not attempts:
        raise ValueError("Finalization requires a collected batch attempt")
    latest = attempts[-1]

    if latest.error is not None or latest.error_file_id is not None:
        records = (
            [record async for record in iter_attempt_records(store, (latest,))]
            if latest.attempt_output_file is not None
            else []
        )
        return FinalizeBatchResult(
            soft_fail=StepSoftFail(error=latest.error or "Batch attempt failed"),
            records=records,
        )

    produced_records = [record async for record in iter_attempt_records(store, attempts)]
    output = output_records(context, store, stage, as_async_iter(produced_records), types)
    encoded = (encode_translation_record(record) async for record in output)
    output_file_id = await store_lines(context, store, encoded)

    await write_task_update(context, TaskUpdate(output_file_id=output_file_id))
    return FinalizeBatchResult(soft_fail=None, records=produced_records)
