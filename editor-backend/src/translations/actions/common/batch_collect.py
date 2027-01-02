import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import update

from src.files.async_storage import AsyncObjectStore
from src.lib.aiter import as_async_iter
from src.translations.actions.actions import ActionTaskContext
from src.translations.actions.common.batch_attempts import (
    iter_attempt_records,
    load_task_attempts_with_outputs,
)
from src.translations.actions.common.files import store_lines
from src.translations.actions.common.inputs import batch_chapter_ids
from src.translations.clients.batch_jobs import (
    BatchJobClient,
    BatchJobId,
    BatchOutputId,
    BatchOutputNotFoundError,
)
from src.translations.codecs.batch_lines import BatchItemFailure, BatchItemSuccess, BatchLineCodec, RawBatchError
from src.translations.jsonl import aiter_jsonl_lines, encode_translation_record
from src.translations.models import TranslationStage, TranslationTaskAttempt
from src.translations.records import FailureErrorEntry, TranslationRecord
from src.translations.types import TranslationDataKey

logger = logging.getLogger(__name__)


def _encode_error_entry(entry: FailureErrorEntry) -> bytes:
    return entry.model_dump_json(exclude_none=True).encode("utf-8") + b"\n"


async def _store_error_entries(
    context: ActionTaskContext,
    store: AsyncObjectStore,
    entries: Sequence[FailureErrorEntry],
) -> UUID | None:
    if not entries:
        return None
    return await store_lines(context, store, as_async_iter(_encode_error_entry(entry) for entry in entries))


@dataclass(frozen=True)
class _ParsedProviderOutput:
    records: dict[UUID, TranslationRecord]
    error_entries: list[FailureErrorEntry]


def _error_entry_chapters(entries: Sequence[FailureErrorEntry]) -> set[UUID]:
    return {entry.chapter_id for entry in entries if entry.chapter_id is not None}


def _first_provider_error_message(entries: Sequence[FailureErrorEntry]) -> str | None:
    for entry in entries:
        if entry.source == "provider_error" and entry.chapter_id is not None and entry.error is not None:
            detail = f"[{entry.code}] {entry.error}" if entry.code else entry.error
            return f"Batch item failed for chapter {entry.chapter_id}: {detail}"
    return None


async def _parse_provider_output(
    *,
    client: BatchJobClient,
    codec: BatchLineCodec[TranslationDataKey],
    provider_output_id: BatchOutputId,
    stream: str,
    expected_chapters: set[UUID],
    prior_ids: set[UUID],
    build_record: Callable[[BatchItemSuccess[TranslationDataKey]], TranslationRecord],
) -> _ParsedProviderOutput:
    salvaged: dict[UUID, TranslationRecord] = {}
    duplicate_ids: set[UUID] = set()
    error_entries: list[FailureErrorEntry] = []

    async for line in aiter_jsonl_lines(client.fetch_batch_output(provider_output_id)):
        try:
            result = codec.decode_result(line)
        except Exception as exc:
            error_entries.append(
                FailureErrorEntry(source="output", error=str(exc), raw=line.decode("utf-8", errors="replace"))
            )
            continue

        if isinstance(result, BatchItemFailure):
            error_entries.append(
                FailureErrorEntry(
                    source="output",
                    chapter_id=result.key.chapter_id,
                    stream=result.key.stream,
                    code=result.code,
                    error=f"Batch item failed for {result.key}: {result.error}",
                )
            )
            continue

        chapter_id = result.key.chapter_id
        if chapter_id not in expected_chapters:
            error_entries.append(
                FailureErrorEntry(
                    source="output",
                    chapter_id=chapter_id,
                    stream=result.key.stream,
                    error=f"Unexpected chapter in output: {chapter_id}",
                )
            )
            continue
        if result.key.stream != stream:
            error_entries.append(
                FailureErrorEntry(
                    source="output",
                    chapter_id=chapter_id,
                    stream=result.key.stream,
                    error=f"Unexpected output stream: {result.key.stream} for chapter {chapter_id}",
                )
            )
            continue
        if chapter_id in prior_ids:
            error_entries.append(
                FailureErrorEntry(
                    source="output",
                    chapter_id=chapter_id,
                    stream=result.key.stream,
                    error=f"Duplicate output stream: {result.key.stream} for chapter {chapter_id}",
                )
            )
            continue
        if chapter_id in salvaged or chapter_id in duplicate_ids:
            duplicate_ids.add(chapter_id)
            salvaged.pop(chapter_id, None)
            error_entries.append(
                FailureErrorEntry(
                    source="output",
                    chapter_id=chapter_id,
                    stream=result.key.stream,
                    error=f"Duplicate output stream: {result.key.stream} for chapter {chapter_id}",
                )
            )
            continue

        try:
            record = build_record(result)
        except Exception as exc:
            error_entries.append(
                FailureErrorEntry(
                    source="output",
                    chapter_id=chapter_id,
                    stream=result.key.stream,
                    error=str(exc),
                )
            )
            continue

        salvaged[chapter_id] = record

    return _ParsedProviderOutput(salvaged, error_entries)


async def _fetch_provider_error_file(
    client: BatchJobClient,
    codec: BatchLineCodec[TranslationDataKey],
    provider_batch_id: BatchJobId,
    task_id: UUID,
) -> list[FailureErrorEntry]:
    entries: list[FailureErrorEntry] = []
    try:
        async for item in codec.decode_errors(client.fetch_batch_errors(provider_batch_id)):
            match item:
                case BatchItemFailure():
                    entries.append(
                        FailureErrorEntry(
                            source="provider_error",
                            chapter_id=item.key.chapter_id,
                            stream=item.key.stream,
                            code=item.code,
                            error=item.error,
                        )
                    )
                case RawBatchError(raw=raw):
                    entries.append(FailureErrorEntry(source="provider_error", raw=raw))
    except Exception as exc:
        logger.warning(
            "Could not fetch provider error file task_id=%s provider_batch_id=%s: %s",
            task_id,
            provider_batch_id,
            exc,
        )
        entries.append(FailureErrorEntry(source="provider_error", error=f"Failed to fetch provider errors: {exc}"))
    return entries


async def collect_batch_attempt(
    context: ActionTaskContext,
    *,
    stage: TranslationStage,
    store: AsyncObjectStore,
    client: BatchJobClient,
    codec: BatchLineCodec[TranslationDataKey],
    stream: str,
    build_record: Callable[[BatchItemSuccess[TranslationDataKey]], TranslationRecord],
) -> None:
    attempts = await load_task_attempts_with_outputs(context)
    if not attempts:
        raise ValueError("Collection requires an active batch attempt")
    latest = attempts[-1]
    prior = attempts[:-1]

    if latest.provider_output_id is None:
        if latest.provider_batch_error is None:
            raise ValueError("Collection requires a provider output ID or provider batch error")
        error_entries = (
            await _fetch_provider_error_file(client, codec, BatchJobId(latest.provider_batch_id), context.task.task_id)
            if latest.provider_batch_id is not None
            else []
        )
        decoded_message = _first_provider_error_message(error_entries)
        if decoded_message is not None:
            summary = f"Provider batch failed: {decoded_message} ({latest.provider_batch_error})"
        else:
            summary = f"Provider batch failed: {latest.provider_batch_error}"
        error_entries.append(
            FailureErrorEntry(source="provider_error", error=f"Provider batch failed: {latest.provider_batch_error}")
        )
        error_file_id = await _store_error_entries(context, store, error_entries)
        await context.db.execute(
            update(TranslationTaskAttempt)
            .where(TranslationTaskAttempt.attempt_id == latest.attempt_id)
            .values(attempt_output_file_id=None, error_file_id=error_file_id, error=summary)
        )
        logger.warning(
            "Collected failed provider batch task_id=%s attempt_num=%s error=%s",
            context.task.task_id,
            latest.attempt_num,
            summary,
        )
        return

    expected_chapters = set(await batch_chapter_ids(context, stage))
    prior_ids = {record.chapter_id async for record in iter_attempt_records(store, prior)}

    try:
        outcome = await _parse_provider_output(
            client=client,
            codec=codec,
            provider_output_id=BatchOutputId(latest.provider_output_id),
            stream=stream,
            expected_chapters=expected_chapters,
            prior_ids=prior_ids,
            build_record=build_record,
        )
    except BatchOutputNotFoundError as exc:
        logger.warning(
            "Provider output unavailable during collect task_id=%s provider_output_id=%s: %s",
            context.task.task_id,
            latest.provider_output_id,
            exc,
        )
        outcome = _ParsedProviderOutput(
            records={},
            error_entries=[FailureErrorEntry(source="provider_error", error=f"Provider output unavailable: {exc}")],
        )

    remaining_ids = expected_chapters - (prior_ids | outcome.records.keys())

    if not outcome.error_entries and not remaining_ids:
        attempt_output_file_id = (
            await store_lines(
                context,
                store,
                as_async_iter(encode_translation_record(record) for record in outcome.records.values()),
            )
            if outcome.records
            else None
        )
        await context.db.execute(
            update(TranslationTaskAttempt)
            .where(TranslationTaskAttempt.attempt_id == latest.attempt_id)
            .values(attempt_output_file_id=attempt_output_file_id, error_file_id=None, error=None)
        )
        logger.info(
            "Collected clean batch attempt task_id=%s attempt_num=%s records=%s",
            context.task.task_id,
            latest.attempt_num,
            len(outcome.records),
        )
        return

    error_entries = list(outcome.error_entries)
    provider_error_entries: list[FailureErrorEntry] = []
    if latest.provider_batch_id is not None:
        provider_error_entries = await _fetch_provider_error_file(
            client, codec, BatchJobId(latest.provider_batch_id), context.task.task_id
        )
        error_entries.extend(provider_error_entries)
    explained_chapters = _error_entry_chapters(error_entries)
    for chapter_id in sorted(remaining_ids - explained_chapters):
        error_entries.append(
            FailureErrorEntry(
                source="missing",
                chapter_id=chapter_id,
                stream=stream,
                error="Missing from provider output",
            )
        )

    salvaged = outcome.records if remaining_ids else {}
    attempt_output_file_id = (
        await store_lines(
            context,
            store,
            as_async_iter(encode_translation_record(record) for record in salvaged.values()),
        )
        if salvaged
        else None
    )
    error_file_id = await _store_error_entries(context, store, error_entries)

    if outcome.error_entries:
        first_error = outcome.error_entries[0]
        message = first_error.error or first_error.raw or "Provider output failed"
    elif (decoded_message := _first_provider_error_message(provider_error_entries)) is not None:
        message = decoded_message
    else:
        first_missing = min(remaining_ids)
        message = f"Missing {len(remaining_ids)} output record(s); first: {stream} for chapter {first_missing}"

    summary = (
        f"Attempt {latest.attempt_num}: salvaged {len(salvaged)} chapter(s), {len(remaining_ids)} remaining ({message})"
    )
    await context.db.execute(
        update(TranslationTaskAttempt)
        .where(TranslationTaskAttempt.attempt_id == latest.attempt_id)
        .values(attempt_output_file_id=attempt_output_file_id, error_file_id=error_file_id, error=summary)
    )
    logger.warning(
        "Collected partial/failed batch attempt task_id=%s attempt_num=%s salvaged=%s remaining=%s",
        context.task.task_id,
        latest.attempt_num,
        len(salvaged),
        len(remaining_ids),
    )
