"""Translate chapters through provider-neutral batch inference, using memories when the job loads them."""

import json
import logging
import re
from collections.abc import AsyncIterator, Collection, Sequence
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.files.access import fetch_file, get_file
from src.files.async_storage import AsyncObjectStore
from src.files.dependencies import get_async_object_store
from src.translations.actions.actions import (
    ActionStepSpec,
    ActionTaskContext,
    FinalStepSpec,
    PollSpec,
    StepSpec,
    TaskUpdate,
    register_steps,
)
from src.translations.actions.common.files import store_lines
from src.translations.actions.common.inputs import (
    StageTypes,
    group_by_chapter,
    resolve_inputs,
    select_streams,
    stage_types,
)
from src.translations.actions.common.prompts import format_memories
from src.translations.actions.common.recovery import (
    finalize_batch_attempt,
    plan_batch_retry,
    poll_batch_attempt,
    recover_batch_attempt,
)
from src.translations.actions.common.staging import (
    build_staged_chapter_output,
    normalize_translated_title,
    stage_chapter_outputs,
    upsert_staged_chapter_outputs,
)
from src.translations.actions.common.task_updates import apply_task_update
from src.translations.actions.configs import TranslateConfig
from src.translations.actions.execution.taskiq_actions import TaskiqActionCallbacks
from src.translations.actions.registry import ACTION_CALLBACKS
from src.translations.broker import broker, schedule_source
from src.translations.clients.registry import get_batch_client
from src.translations.codecs.batch_lines import (
    BatchItem,
    BatchItemSuccess,
    BatchLineCodec,
    InferenceMessage,
    InferenceRequest,
)
from src.translations.codecs.registry import get_codec
from src.translations.models import TranslationStage
from src.translations.records import ChapterRecord, ConventionsRecord, MemoriesRecord, TermsRecord, TranslationRecord
from src.translations.task_names import (
    TRANSLATE_FINALIZE,
    TRANSLATE_POLL,
    TRANSLATE_PREPARE,
    TRANSLATE_RECOVER,
    TRANSLATE_SUBMIT,
)
from src.translations.types import TranslationDataKey, TranslationTaskStatus

_PREPARE_LEASE_SECONDS = 300
_SUBMIT_LEASE_SECONDS = 300
_FINALIZE_LEASE_SECONDS = 300
_RECOVER_LEASE_SECONDS = 300
_TITLE_LINE_RE = re.compile(r"^\s*<title>(.*?)</title>\s*(?:\r?\n|$)", re.IGNORECASE)
logger = logging.getLogger(__name__)


def _parse_translated_chapter(text: str) -> tuple[str | None, str]:
    match = _TITLE_LINE_RE.match(text)
    if match is None:
        return None, text
    title = normalize_translated_title(match.group(1))
    body = text[match.end() :].lstrip("\r\n")
    return title, body


async def _stage_salvaged(
    session: AsyncSession,
    job_id: UUID,
    stage_id: UUID,
    records: Sequence[TranslationRecord],
) -> None:
    rows = [
        build_staged_chapter_output(job_id, stage_id, record)
        for record in records
        if isinstance(record, ChapterRecord) and record.stream == "chapter"
    ]
    await upsert_staged_chapter_outputs(session, rows)


def _build_chapter_record(result: BatchItemSuccess[TranslationDataKey]) -> ChapterRecord:
    translated_title, translated_body = _parse_translated_chapter(result.text)
    return ChapterRecord(
        chapter_id=result.key.chapter_id,
        stream=result.key.stream,
        payload=translated_body,
        title=translated_title,
    )


async def _stage(context: ActionTaskContext) -> tuple[TranslationStage, TranslateConfig]:
    stage = await context.db.get(TranslationStage, context.task.stage_id)
    await context.db.commit()
    if stage is None or stage.action != "translate":
        raise ValueError("Translation callbacks require a translate stage")
    return stage, TranslateConfig.model_validate(stage.config)


async def _encode_requests(
    context: ActionTaskContext,
    store: AsyncObjectStore,
    stage: TranslationStage,
    config: TranslateConfig,
    codec: BatchLineCodec[TranslationDataKey],
    types: StageTypes,
    *,
    skip_chapter_ids: Collection[UUID] = (),
) -> AsyncIterator[bytes]:
    instructions = (
        f"Translate the supplied novel chapter into {config.target_language}. "
        "Preserve its meaning, narrative voice, dialogue, and paragraph structure. "
        "Return only the translated chapter, without commentary or Markdown fences."
    )
    title_instructions = (
        " Translate the supplied chapter title as well, using the same tone, canonical term translations, "
        "and conventions as the chapter body. Output the translated title on the very first line wrapped "
        "in <title>...</title>, followed by a blank line and the translated chapter body. Keep the title "
        f"concise and natural in {config.target_language}, without surrounding quotes, Markdown formatting, "
        'or a redundant chapter-number prefix (omit "Chapter N:" since chapter numbers are displayed '
        "separately; if the source title is only a chapter number with no subtitle, translate it normally). "
        "Do not repeat the chapter title at the start of the chapter body."
    )
    memory_instructions = (
        " Use the context memories for consistent names and continuity; translate only the supplied chapter."
    )
    extra_instructions = "\n\n" + config.instructions if config.instructions else ""
    skipped = frozenset(skip_chapter_ids)
    records = select_streams(resolve_inputs(context, store, stage, types.before), types.declared)

    async for inputs in group_by_chapter(records, streams=types.before.keys() & types.declared):
        chapter = inputs["chapter"]
        memories = inputs.get("memories")
        terms = inputs.get("terms")
        conventions = inputs.get("conventions")
        if not isinstance(chapter, ChapterRecord):
            raise ValueError("Translation requires chapter records in the chapter stream")
        if chapter.chapter_id in skipped:
            continue
        system = instructions
        sections: list[str] = []
        if memories is not None:
            if not isinstance(memories, MemoriesRecord):
                raise ValueError("Translation requires memories records in the memories stream")
            system += memory_instructions
            sections.append(f"Context memories:\n{format_memories(memories.payload)}")
        if terms is not None:
            if not isinstance(terms, TermsRecord):
                raise ValueError("Translation requires terms records in the terms stream")
            system += (
                " Use the supplied canonical term translations for exact source forms,"
                " preserving the source's choice of names and aliases."
            )
            sections.append("Canonical term translations:\n" + json.dumps(terms.payload, ensure_ascii=False))
        if conventions is not None:
            if not isinstance(conventions, ConventionsRecord):
                raise ValueError("Translation requires conventions records in the conventions stream")
            system += " Follow the supplied naming and style conventions."
            sections.append(
                "Translation conventions:\n"
                + json.dumps([rule.model_dump(mode="json") for rule in conventions.payload], ensure_ascii=False)
            )
        source_title = chapter.title.strip() if chapter.title else ""
        if source_title:
            system += title_instructions
            sections.append(f"Chapter title: {source_title}")
        prompt = "\n\n".join([*sections, f"Chapter to translate:\n{chapter.payload}"]) if sections else chapter.payload
        item = BatchItem(
            key=chapter.key,
            request=InferenceRequest(
                model=config.model,
                messages=(
                    InferenceMessage(role="system", content=system + extra_instructions),
                    InferenceMessage(role="user", content=prompt),
                ),
                temperature=config.temperature,
                max_output_tokens=config.max_output_tokens,
            ),
        )
        yield codec.encode_request(item)


@apply_task_update
async def prepare(context: ActionTaskContext) -> TaskUpdate:
    stage, config = await _stage(context)
    store, codec = get_async_object_store(), get_codec(config.model)
    types = await stage_types(context.db, stage)
    request_file_id = await store_lines(context, store, _encode_requests(context, store, stage, config, codec, types))
    return TaskUpdate(request_file_id=request_file_id)


@apply_task_update
async def submit(context: ActionTaskContext) -> TaskUpdate:
    if context.task.provider_batch_id is not None:
        return TaskUpdate()
    if context.task.request_file_id is None:
        raise ValueError("Submission requires a prepared request file")
    _, config = await _stage(context)
    client = get_batch_client(config.model)
    store = get_async_object_store()
    request_file_id = context.task.request_file_id

    stored_file = await get_file(context.db, request_file_id)
    await context.db.commit()
    job_id = await client.create_batch_job(fetch_file(store, stored_file))
    if not job_id:
        raise ValueError("Batch client returned an empty job ID")
    logger.info(
        "Translation batch submitted task_id=%s model=%s provider_batch_id=%s",
        context.task.task_id,
        config.model,
        job_id,
    )
    return TaskUpdate(provider_batch_id=job_id)


async def poll(context: ActionTaskContext) -> bool:
    _, config = await _stage(context)
    return await poll_batch_attempt(
        context,
        store=get_async_object_store(),
        client=get_batch_client(config.model),
        codec=get_codec(config.model),
    )


@apply_task_update
@stage_chapter_outputs
async def finalize(context: ActionTaskContext) -> TaskUpdate:
    if context.task.provider_output_id is None:
        raise ValueError("Finalization requires a provider output ID")
    stage, config = await _stage(context)
    codec = get_codec(config.model)
    client = get_batch_client(config.model)
    store = get_async_object_store()
    types = await stage_types(context.db, stage)
    job_id, stage_id = stage.job_id, stage.stage_id
    return await finalize_batch_attempt(
        context,
        stage=stage,
        store=store,
        client=client,
        codec=codec,
        stream="chapter",
        types=types,
        build_record=_build_chapter_record,
        on_salvaged=lambda db, records: _stage_salvaged(db, job_id, stage_id, records),
    )


@apply_task_update
async def recover(context: ActionTaskContext) -> TaskUpdate:
    stage, config = await _stage(context)
    store = get_async_object_store()
    codec = get_codec(config.model)
    client = get_batch_client(config.model)
    types = await stage_types(context.db, stage)
    job_id, stage_id = stage.job_id, stage.stage_id
    return await recover_batch_attempt(
        context,
        stage=stage,
        store=store,
        client=client,
        codec=codec,
        stream="chapter",
        build_record=_build_chapter_record,
        build_requests=lambda skip_ids: _encode_requests(
            context, store, stage, config, codec, types, skip_chapter_ids=skip_ids
        ),
        on_salvaged=lambda db, records: _stage_salvaged(db, job_id, stage_id, records),
    )


STEPS: tuple[ActionStepSpec, ...] = (
    StepSpec(
        prepare,
        step_name=TRANSLATE_PREPARE,
        expect=TranslationTaskStatus.READY,
        during=TranslationTaskStatus.PREPARING,
        finish=TranslationTaskStatus.PREPARED,
        next_step=TRANSLATE_SUBMIT,
        lease_seconds=_PREPARE_LEASE_SECONDS,
    ),
    StepSpec(
        submit,
        step_name=TRANSLATE_SUBMIT,
        expect=TranslationTaskStatus.PREPARED,
        during=TranslationTaskStatus.SUBMITTING,
        finish=TranslationTaskStatus.PROCESSING,
        next_step=TRANSLATE_POLL,
        lease_seconds=_SUBMIT_LEASE_SECONDS,
    ),
    PollSpec(
        poll,
        step_name=TRANSLATE_POLL,
        expect=TranslationTaskStatus.PROCESSING,
        during=TranslationTaskStatus.PROCESSING,
        finish=TranslationTaskStatus.PROCESSED,
        next_step=TRANSLATE_FINALIZE,
        interval_seconds=60,
    ),
    FinalStepSpec(
        finalize,
        step_name=TRANSLATE_FINALIZE,
        expect=TranslationTaskStatus.PROCESSED,
        during=TranslationTaskStatus.FINALIZING,
        lease_seconds=_FINALIZE_LEASE_SECONDS,
    ),
    StepSpec(
        recover,
        step_name=TRANSLATE_RECOVER,
        expect=TranslationTaskStatus.RECOVERING,
        during=TranslationTaskStatus.RECOVERING,
        finish=TranslationTaskStatus.PREPARED,
        next_step=TRANSLATE_SUBMIT,
        lease_seconds=_RECOVER_LEASE_SECONDS,
    ),
)

callbacks = TaskiqActionCallbacks(broker, schedule_source, ACTION_CALLBACKS)
register_steps(callbacks, STEPS, retry_planner=plan_batch_retry)
