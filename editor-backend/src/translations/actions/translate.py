"""Translate chapters through provider-neutral batch inference, using memories when the job loads them."""

import json
import logging
import re
from collections.abc import AsyncIterator

from src.files.access import fetch_file, get_file
from src.files.dependencies import get_async_object_store
from src.novels.constants import MAX_CHAPTER_TITLE_LEN
from src.translations.actions.actions import (
    ActionStepSpec,
    ActionTaskContext,
    FinalStepSpec,
    PollSpec,
    StepSpec,
    register_steps,
)
from src.translations.actions.common.files import store_lines
from src.translations.actions.common.inputs import (
    group_by_chapter,
    resolve_inputs,
    select_streams,
    stage_types,
)
from src.translations.actions.common.outputs import output_records
from src.translations.actions.common.prompts import format_memories
from src.translations.actions.common.recovery import plan_batch_retry
from src.translations.actions.common.staging import stage_chapter_outputs
from src.translations.actions.configs import TranslateConfig
from src.translations.actions.execution.taskiq_actions import TaskiqActionCallbacks
from src.translations.actions.registry import ACTION_CALLBACKS
from src.translations.broker import broker, schedule_source
from src.translations.clients.batch_jobs import (
    BatchJobComplete,
    BatchJobFailed,
    BatchJobId,
    BatchJobPending,
    BatchOutputId,
)
from src.translations.clients.registry import get_batch_client
from src.translations.codecs.batch_lines import BatchItem, BatchItemFailure, InferenceMessage, InferenceRequest
from src.translations.codecs.registry import get_codec
from src.translations.jsonl import aiter_jsonl_lines, encode_translation_record
from src.translations.models import TranslationStage
from src.translations.records import ChapterRecord, ConventionsRecord, MemoriesRecord, TermsRecord
from src.translations.task_names import (
    TRANSLATE_FINALIZE,
    TRANSLATE_POLL,
    TRANSLATE_PREPARE,
    TRANSLATE_SUBMIT,
)
from src.translations.types import TranslationTaskStatus

_PREPARE_LEASE_SECONDS = 300
_SUBMIT_LEASE_SECONDS = 300
_FINALIZE_LEASE_SECONDS = 300
_TITLE_LINE_RE = re.compile(r"^\s*<title>(.*?)</title>\s*(?:\r?\n|$)", re.IGNORECASE)
logger = logging.getLogger(__name__)


def _normalize_translated_title(raw: str) -> str | None:
    normalized = " ".join(raw.split())
    if not normalized:
        return None
    if len(normalized) > MAX_CHAPTER_TITLE_LEN:
        return normalized[:MAX_CHAPTER_TITLE_LEN].rstrip()
    return normalized


def _parse_translated_chapter(text: str) -> tuple[str | None, str]:
    match = _TITLE_LINE_RE.match(text)
    if match is None:
        return None, text
    title = _normalize_translated_title(match.group(1))
    body = text[match.end() :].lstrip("\r\n")
    return title, body


async def _stage(context: ActionTaskContext) -> tuple[TranslationStage, TranslateConfig]:
    stage = await context.db.get(TranslationStage, context.task.stage_id)
    await context.db.commit()
    if stage is None or stage.action != "translate":
        raise ValueError("Translation callbacks require a translate stage")
    return stage, TranslateConfig.model_validate(stage.config)


async def prepare(context: ActionTaskContext) -> None:
    stage, config = await _stage(context)
    store, codec = get_async_object_store(), get_codec(config.model)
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
    types = await stage_types(context.db, stage)
    records = select_streams(resolve_inputs(context, store, stage, types.before), types.declared)

    async def requests() -> AsyncIterator[bytes]:
        async for inputs in group_by_chapter(records, streams=types.before.keys() & types.declared):
            chapter = inputs["chapter"]
            memories = inputs.get("memories")
            terms = inputs.get("terms")
            conventions = inputs.get("conventions")
            if not isinstance(chapter, ChapterRecord):
                raise ValueError("Translation requires chapter records in the chapter stream")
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
            prompt = (
                "\n\n".join([*sections, f"Chapter to translate:\n{chapter.payload}"]) if sections else chapter.payload
            )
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

    context.task.request_file_id = await store_lines(context, store, requests())


async def submit(context: ActionTaskContext) -> None:
    if context.task.provider_batch_id is not None:
        return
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
    context.task.provider_batch_id = job_id
    logger.info(
        "Translation batch submitted task_id=%s model=%s provider_batch_id=%s",
        context.task.task_id,
        config.model,
        job_id,
    )


async def poll(context: ActionTaskContext) -> bool:
    if context.task.provider_batch_id is None:
        raise ValueError("Polling requires a provider batch ID")
    _, config = await _stage(context)
    result = await get_batch_client(config.model).poll_batch_job(BatchJobId(context.task.provider_batch_id))
    match result:
        case BatchJobPending():
            return False
        case BatchJobComplete(output_id=output_id):
            if not output_id:
                raise ValueError("Batch client returned an empty output ID")
            context.task.provider_output_id = output_id
            logger.info(
                "Translation batch ready task_id=%s provider_batch_id=%s provider_output_id=%s",
                context.task.task_id,
                context.task.provider_batch_id,
                output_id,
            )
            return True
        case BatchJobFailed(error=error):
            raise RuntimeError(f"Provider batch failed: {error}")


@stage_chapter_outputs
async def finalize(context: ActionTaskContext) -> None:
    if context.task.provider_output_id is None:
        raise ValueError("Finalization requires a provider output ID")
    stage, config = await _stage(context)
    codec = get_codec(config.model)
    client = get_batch_client(config.model)
    store = get_async_object_store()
    output_id = BatchOutputId(context.task.provider_output_id)

    async def records() -> AsyncIterator[ChapterRecord]:
        async for line in aiter_jsonl_lines(client.fetch_batch_output(output_id)):
            result = codec.decode_result(line)
            if isinstance(result, BatchItemFailure):
                raise ValueError(f"Translation result failed for {result.key}: {result.error}")
            translated_title, translated_body = _parse_translated_chapter(result.text)
            yield ChapterRecord(
                chapter_id=result.key.chapter_id,
                stream=result.key.stream,
                payload=translated_body,
                title=translated_title,
            )

    output = output_records(context, store, stage, records(), await stage_types(context.db, stage))
    encoded = (encode_translation_record(record) async for record in output)
    context.task.output_file_id = await store_lines(context, store, encoded)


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
)

callbacks = TaskiqActionCallbacks(broker, schedule_source, ACTION_CALLBACKS)
register_steps(callbacks, STEPS, retry_planner=plan_batch_retry)
