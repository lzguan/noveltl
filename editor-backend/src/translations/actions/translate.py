"""Translate chapters through provider-neutral batch inference, using memories when the job loads them."""

import json
import re
from collections.abc import AsyncIterator, Collection
from uuid import UUID

from src.files.async_storage import AsyncObjectStore
from src.files.dependencies import get_async_object_store
from src.translations.actions.actions import (
    ActionStepSpec,
    ActionTaskContext,
    FinalStepSpec,
    PollSpec,
    StepSoftFail,
    StepSpec,
    register_steps,
)
from src.translations.actions.common.batch_attempts import (
    create_batch_attempt,
    poll_batch_attempt,
    submit_batch_attempt,
)
from src.translations.actions.common.batch_collect import collect_batch_attempt
from src.translations.actions.common.batch_finalize import finalize_batch_attempt
from src.translations.actions.common.batch_recovery import plan_batch_retry, recover_batch_attempt
from src.translations.actions.common.files import store_lines
from src.translations.actions.common.inputs import (
    StageTypes,
    group_by_chapter,
    resolve_inputs,
    select_streams,
    stage_types,
)
from src.translations.actions.common.prompts import format_memories_for_translation
from src.translations.actions.common.staging import normalize_translated_title, stage_chapter_records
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
from src.translations.records import ChapterRecord, ConventionsRecord, MemoriesRecord, TermsRecord
from src.translations.task_names import (
    TRANSLATE_COLLECT,
    TRANSLATE_FINALIZE,
    TRANSLATE_POLL,
    TRANSLATE_PREPARE,
    TRANSLATE_RECOVER,
    TRANSLATE_SUBMIT,
)
from src.translations.types import ModelName, TranslationDataKey, TranslationTaskStatus

_PREPARE_LEASE_SECONDS = 300
_SUBMIT_LEASE_SECONDS = 300
_COLLECT_LEASE_SECONDS = 300
_FINALIZE_LEASE_SECONDS = 300
_RECOVER_LEASE_SECONDS = 300
_TITLE_LINE_RE = re.compile(r"^\s*<title>(.*?)</title>\s*(?:\r?\n|$)", re.IGNORECASE)
_UNCLOSED_TITLE_LINE_RE = re.compile(r"^\s*<title>([^\r\n<]+?)\s*\r?\n\s*\r?\n", re.IGNORECASE)
_MIN_AUTO_OUTPUT_TOKENS = 2048
_MAX_AUTO_OUTPUT_TOKENS = 16384
_AUTO_OUTPUT_TOKENS_PER_CHAR = 2.5
_AUTO_OUTPUT_TOKENS_OVERHEAD = 512
_DEFAULT_PRESENCE_PENALTIES: dict[ModelName, float] = {
    "qwen3.5-plus": 0.2,
    "qwen-plus": 0.2,
    "qwen-flash": 0.2,
    "qwen-flash-sync": 0.2,
}


def _resolve_max_output_tokens(configured: int | None, source_title: str, source_body: str) -> int:
    if configured is not None:
        return configured
    source_chars = len(source_title) + len(source_body)
    scaled = int(source_chars * _AUTO_OUTPUT_TOKENS_PER_CHAR) + _AUTO_OUTPUT_TOKENS_OVERHEAD
    return min(_MAX_AUTO_OUTPUT_TOKENS, max(_MIN_AUTO_OUTPUT_TOKENS, scaled))


def _resolve_presence_penalty(model: ModelName, configured: float | None) -> float | None:
    if configured is not None:
        return configured
    return _DEFAULT_PRESENCE_PENALTIES.get(model)


def _build_chapter_record(result: BatchItemSuccess[TranslationDataKey]) -> ChapterRecord:
    match = _TITLE_LINE_RE.match(result.text)
    if match is None:
        match = _UNCLOSED_TITLE_LINE_RE.match(result.text)
    if match is None:
        translated_title, translated_body = None, result.text
    else:
        translated_title = normalize_translated_title(match.group(1))
        translated_body = result.text[match.end() :].lstrip("\r\n")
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
            sections.append(f"Context memories:\n{format_memories_for_translation(memories.payload)}")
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
                max_output_tokens=_resolve_max_output_tokens(config.max_output_tokens, source_title, chapter.payload),
                presence_penalty=_resolve_presence_penalty(config.model, config.presence_penalty),
            ),
        )
        yield codec.encode_request(item)


async def prepare(context: ActionTaskContext) -> None:
    stage, config = await _stage(context)
    store, codec = get_async_object_store(), get_codec(config.model)
    types = await stage_types(context.db, stage)
    request_file_id = await store_lines(context, store, _encode_requests(context, store, stage, config, codec, types))
    await create_batch_attempt(context.db, context.task.task_id, request_file_id=request_file_id)


async def submit(context: ActionTaskContext) -> None:
    _, config = await _stage(context)
    await submit_batch_attempt(
        context,
        client=get_batch_client(config.model),
        store=get_async_object_store(),
    )


async def poll(context: ActionTaskContext) -> bool:
    _, config = await _stage(context)
    return await poll_batch_attempt(context, client=get_batch_client(config.model))


async def collect(context: ActionTaskContext) -> None:
    stage, config = await _stage(context)
    await collect_batch_attempt(
        context,
        stage=stage,
        store=get_async_object_store(),
        client=get_batch_client(config.model),
        codec=get_codec(config.model),
        stream="chapter",
        build_record=_build_chapter_record,
    )


async def finalize(context: ActionTaskContext) -> StepSoftFail | None:
    stage, config = await _stage(context)
    store = get_async_object_store()
    types = await stage_types(context.db, stage)
    result = await finalize_batch_attempt(
        context, stage=stage, store=store, types=types, client=get_batch_client(config.model)
    )
    await stage_chapter_records(context.db, stage.job_id, stage.stage_id, result.records)
    return result.soft_fail


async def recover(context: ActionTaskContext) -> None:
    stage, config = await _stage(context)
    store = get_async_object_store()
    codec = get_codec(config.model)
    types = await stage_types(context.db, stage)
    await recover_batch_attempt(
        context,
        stage=stage,
        store=store,
        build_requests=lambda skip_ids: _encode_requests(
            context, store, stage, config, codec, types, skip_chapter_ids=skip_ids
        ),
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
        next_step=TRANSLATE_COLLECT,
        interval_seconds=60,
    ),
    StepSpec(
        collect,
        step_name=TRANSLATE_COLLECT,
        expect=TranslationTaskStatus.PROCESSED,
        during=TranslationTaskStatus.COLLECTING,
        finish=TranslationTaskStatus.COLLECTED,
        next_step=TRANSLATE_FINALIZE,
        lease_seconds=_COLLECT_LEASE_SECONDS,
    ),
    FinalStepSpec(
        finalize,
        step_name=TRANSLATE_FINALIZE,
        expect=TranslationTaskStatus.COLLECTED,
        during=TranslationTaskStatus.FINALIZING,
        lease_seconds=_FINALIZE_LEASE_SECONDS,
        soft_fail=TranslationTaskStatus.RECOVERING,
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
