"""Shared retry planning, eager failure archiving, and partial-failure recovery helpers for batch actions."""

import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Collection, Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.files.access import fetch_file
from src.files.async_storage import AsyncObjectStore
from src.files.models import StoredFile
from src.lib.aiter import achain, as_async_iter
from src.translations.actions.actions import ActionTaskContext, RetryPlan, TaskUpdate
from src.translations.actions.common.files import store_lines
from src.translations.actions.common.inputs import StageTypes, batch_chapter_ids
from src.translations.actions.common.outputs import output_records
from src.translations.actions.common.task_updates import write_task_update
from src.translations.actions.execution.runner import ArchiveFailureError, TaskFailureArchive
from src.translations.clients.batch_jobs import (
    BatchJobClient,
    BatchJobComplete,
    BatchJobFailed,
    BatchJobId,
    BatchJobPending,
    BatchOutputId,
    BatchOutputNotFoundError,
)
from src.translations.codecs.batch_lines import BatchItemFailure, BatchItemSuccess, BatchLineCodec, RawBatchError
from src.translations.jsonl import aiter_jsonl_lines, aiter_translation_records, encode_translation_record
from src.translations.models import TranslationStage, TranslationTask, TranslationTaskFailure
from src.translations.records import FailureErrorEntry, TranslationRecord
from src.translations.tasks.retry import CANCELLED_ERROR
from src.translations.types import TranslationDataKey
from src.translations.types import TranslationTaskStatus as State

logger = logging.getLogger(__name__)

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


@dataclass(frozen=True)
class _ArchivedFailure:
    attempt_num: int
    provider_batch_id: str | None
    provider_output_id: str | None
    partial_output_file: StoredFile | None


def _next_attempt_num(failures: Sequence[_ArchivedFailure]) -> int:
    return (failures[-1].attempt_num + 1) if failures else 1


async def _load_archived_failures(context: ActionTaskContext) -> tuple[_ArchivedFailure, ...]:
    rows = (
        await context.db.execute(
            select(
                TranslationTaskFailure.attempt_num,
                TranslationTaskFailure.provider_batch_id,
                TranslationTaskFailure.provider_output_id,
                StoredFile,
            )
            .outerjoin(StoredFile, StoredFile.file_id == TranslationTaskFailure.partial_output_file_id)
            .where(TranslationTaskFailure.task_id == context.task.task_id)
            .order_by(TranslationTaskFailure.attempt_num)
        )
    ).all()
    await context.db.commit()
    return tuple(
        _ArchivedFailure(attempt_num, provider_batch_id, provider_output_id, stored_file)
        for attempt_num, provider_batch_id, provider_output_id, stored_file in rows
    )


async def _iter_archived_records(
    store: AsyncObjectStore, failures: Sequence[_ArchivedFailure]
) -> AsyncIterator[TranslationRecord]:
    for failure in failures:
        if failure.partial_output_file is not None:
            async for record in aiter_translation_records(fetch_file(store, failure.partial_output_file)):
                yield record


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
    error_chapters: set[UUID]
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
    archived_ids: set[UUID],
    build_record: Callable[[BatchItemSuccess[TranslationDataKey]], TranslationRecord],
) -> _ParsedProviderOutput:
    """Download and parse a provider output JSONL into valid records and per-line errors.

    Bad lines (decode, validation, duplicate, or build_record failures) are recorded in
    error_entries instead of aborting. Transport errors from fetch_batch_output propagate.
    """
    salvaged: dict[UUID, TranslationRecord] = {}
    recorded_error_chapters: set[UUID] = set()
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
            recorded_error_chapters.add(result.key.chapter_id)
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
        if chapter_id in archived_ids or chapter_id in salvaged:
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
            recorded_error_chapters.add(chapter_id)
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

    return _ParsedProviderOutput(salvaged, recorded_error_chapters, error_entries)


async def _fetch_provider_error_file(
    client: BatchJobClient,
    codec: BatchLineCodec[TranslationDataKey],
    provider_batch_id: BatchJobId,
    task_id: UUID,
) -> list[FailureErrorEntry]:
    """Fetch and decode the provider's separate batch error stream as best-effort audit entries; never raises."""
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


async def poll_batch_attempt(
    context: ActionTaskContext,
    *,
    store: AsyncObjectStore,
    client: BatchJobClient,
    codec: BatchLineCodec[TranslationDataKey],
) -> bool:
    provider_batch_id = context.task.provider_batch_id
    if provider_batch_id is None:
        raise ValueError("Polling requires a provider batch ID")
    result = await client.poll_batch_job(BatchJobId(provider_batch_id))
    match result:
        case BatchJobPending():
            return False
        case BatchJobComplete(output_id=output_id):
            if not output_id:
                raise ValueError("Batch client returned an empty output ID")
            await write_task_update(context, TaskUpdate(provider_output_id=output_id))
            logger.info(
                "Batch ready task_id=%s provider_batch_id=%s provider_output_id=%s",
                context.task.task_id,
                provider_batch_id,
                output_id,
            )
            return True
        case BatchJobFailed(error=error):
            failures = await _load_archived_failures(context)
            error_entries = await _fetch_provider_error_file(
                client, codec, BatchJobId(provider_batch_id), context.task.task_id
            )
            decoded_message = _first_provider_error_message(error_entries)
            if decoded_message is not None:
                cause = RuntimeError(f"Provider batch failed: {decoded_message} ({error})")
            else:
                cause = RuntimeError(f"Provider batch failed: {error}")
            error_entries.append(FailureErrorEntry(source="provider_error", error=f"Provider batch failed: {error}"))
            error_file_id = await _store_error_entries(context, store, error_entries)
            raise ArchiveFailureError(
                cause,
                TaskFailureArchive(
                    attempt_num=_next_attempt_num(failures),
                    request_file_id=context.task.request_file_id,
                    partial_output_file_id=None,
                    error_file_id=error_file_id,
                    provider_batch_id=provider_batch_id,
                    provider_output_id=None,
                    error=str(cause),
                ),
            )


async def finalize_batch_attempt(
    context: ActionTaskContext,
    *,
    stage: TranslationStage,
    store: AsyncObjectStore,
    client: BatchJobClient,
    codec: BatchLineCodec[TranslationDataKey],
    stream: str,
    types: StageTypes,
    build_record: Callable[[BatchItemSuccess[TranslationDataKey]], TranslationRecord],
    # TODO(#222): Remove once collect -> finalize handles local staging directly.
    on_salvaged: Callable[[AsyncSession, Sequence[TranslationRecord]], Awaitable[None]] | None = None,
) -> TaskUpdate:
    if context.task.provider_output_id is None:
        raise ValueError("Finalization requires a provider output ID")

    expected_chapters = set(await batch_chapter_ids(context, stage))
    failures = await _load_archived_failures(context)
    has_archived_partials = any(f.partial_output_file is not None for f in failures)
    archived_ids = (
        {record.chapter_id async for record in _iter_archived_records(store, failures)}
        if has_archived_partials
        else set()
    )

    try:
        outcome = await _parse_provider_output(
            client=client,
            codec=codec,
            provider_output_id=BatchOutputId(context.task.provider_output_id),
            stream=stream,
            expected_chapters=expected_chapters,
            archived_ids=archived_ids,
            build_record=build_record,
        )
    except BatchOutputNotFoundError as exc:
        logger.warning(
            "Provider output unavailable during finalize task_id=%s provider_output_id=%s: %s",
            context.task.task_id,
            context.task.provider_output_id,
            exc,
        )
        outcome = _ParsedProviderOutput(
            records={},
            error_chapters=set(),
            error_entries=[FailureErrorEntry(source="provider_error", error=f"Provider output unavailable: {exc}")],
        )
    remaining_ids = expected_chapters - (archived_ids | outcome.records.keys())

    if not outcome.error_entries and not remaining_ids:
        new_records = as_async_iter(outcome.records.values())
        produced = (
            achain(_iter_archived_records(store, failures), new_records) if has_archived_partials else new_records
        )
        output = output_records(context, store, stage, produced, types)
        encoded = (encode_translation_record(record) async for record in output)
        output_file_id = await store_lines(context, store, encoded)
        return TaskUpdate(output_file_id=output_file_id)

    error_entries = list(outcome.error_entries)
    provider_error_entries: list[FailureErrorEntry] = []
    if context.task.provider_batch_id is not None:
        provider_error_entries = await _fetch_provider_error_file(
            client, codec, BatchJobId(context.task.provider_batch_id), context.task.task_id
        )
        error_entries.extend(provider_error_entries)
    explained_chapters = outcome.error_chapters | _error_entry_chapters(provider_error_entries)
    for chapter_id in sorted(remaining_ids - explained_chapters):
        error_entries.append(
            FailureErrorEntry(
                source="missing",
                chapter_id=chapter_id,
                stream=stream,
                error="Missing from provider output",
            )
        )

    salvaged_to_archive = outcome.records if remaining_ids else {}
    partial_output_file_id = (
        await store_lines(
            context, store, as_async_iter(encode_translation_record(record) for record in salvaged_to_archive.values())
        )
        if salvaged_to_archive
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

    attempt_num = _next_attempt_num(failures)
    summary = (
        f"Archived attempt {attempt_num}: salvaged {len(salvaged_to_archive)} chapter(s), "
        f"{len(remaining_ids)} remaining ({message})"
    )
    salvaged_records = tuple(salvaged_to_archive.values())

    async def _on_archive(session: AsyncSession) -> None:
        if on_salvaged is not None and salvaged_records:
            await on_salvaged(session, salvaged_records)

    raise ArchiveFailureError(
        ValueError(message),
        TaskFailureArchive(
            attempt_num=attempt_num,
            request_file_id=context.task.request_file_id,
            partial_output_file_id=partial_output_file_id,
            error_file_id=error_file_id,
            provider_batch_id=context.task.provider_batch_id,
            provider_output_id=context.task.provider_output_id,
            error=summary,
        ),
        on_archive=_on_archive if (on_salvaged is not None and salvaged_records) else None,
    )


async def recover_batch_attempt(
    context: ActionTaskContext,
    *,
    stage: TranslationStage,
    store: AsyncObjectStore,
    client: BatchJobClient,
    codec: BatchLineCodec[TranslationDataKey],
    stream: str,
    build_record: Callable[[BatchItemSuccess[TranslationDataKey]], TranslationRecord],
    build_requests: Callable[[Collection[UUID]], AsyncIterator[bytes]],
    # TODO(#222): Remove once collect -> finalize eliminates provider-fetch fallback in recover.
    on_salvaged: Callable[[AsyncSession, Sequence[TranslationRecord]], Awaitable[None]] | None = None,
) -> TaskUpdate:
    expected_chapters = set(await batch_chapter_ids(context, stage))
    failures = await _load_archived_failures(context)
    archived_ids = {record.chapter_id async for record in _iter_archived_records(store, failures)}

    old_request_file_id = context.task.request_file_id
    old_provider_batch_id = context.task.provider_batch_id
    old_provider_output_id = context.task.provider_output_id
    already_archived = (old_provider_batch_id is None and old_provider_output_id is None) or any(
        f.provider_batch_id == old_provider_batch_id and f.provider_output_id == old_provider_output_id
        for f in failures
    )

    if already_archived:
        completed_ids = set(archived_ids)
        remaining_ids = expected_chapters - completed_ids
        if not remaining_ids:
            logger.warning(
                "Recovery found all chapters already archived task_id=%s; rebuilding full batch",
                context.task.task_id,
            )
            completed_ids = set()
            remaining_ids = set(expected_chapters)
        new_request_file_id = await store_lines(context, store, build_requests(completed_ids))
        logger.info(
            "Batch recovery prepared retry from archived partials task_id=%s remaining=%s",
            context.task.task_id,
            len(remaining_ids),
        )
        return TaskUpdate(
            request_file_id=new_request_file_id,
            provider_batch_id=None,
            provider_output_id=None,
        )

    salvaged: dict[UUID, TranslationRecord] = {}
    recorded_error_chapters: set[UUID] = set()
    error_entries: list[FailureErrorEntry] = []
    if old_provider_output_id is not None:
        try:
            outcome = await _parse_provider_output(
                client=client,
                codec=codec,
                provider_output_id=BatchOutputId(old_provider_output_id),
                stream=stream,
                expected_chapters=expected_chapters,
                archived_ids=archived_ids,
                build_record=build_record,
            )
            salvaged = outcome.records
            recorded_error_chapters = outcome.error_chapters
            error_entries = outcome.error_entries
        except BatchOutputNotFoundError as exc:
            logger.warning(
                "Provider output unavailable during recovery task_id=%s provider_output_id=%s: %s",
                context.task.task_id,
                old_provider_output_id,
                exc,
            )
            error_entries = [FailureErrorEntry(source="provider_error", error=f"Provider output unavailable: {exc}")]

    if old_provider_batch_id is not None:
        provider_error_entries = await _fetch_provider_error_file(
            client, codec, BatchJobId(old_provider_batch_id), context.task.task_id
        )
        error_entries.extend(provider_error_entries)
        recorded_error_chapters |= _error_entry_chapters(provider_error_entries)

    completed_ids = archived_ids | salvaged.keys()
    remaining_ids = expected_chapters - completed_ids
    if not remaining_ids:
        # Provider output actually contained every remaining chapter (e.g. finalize failed on a transient S3 error).
        # Avoid submitting an empty batch by rebuilding all unarchived chapters without recording a false partial.
        logger.warning(
            "Recovery found all chapters valid task_id=%s; rebuilding %d unarchived chapter(s)",
            context.task.task_id,
            len(expected_chapters - archived_ids),
        )
        salvaged = {}
        completed_ids = set(archived_ids)
        remaining_ids = expected_chapters - archived_ids

    for chapter_id in sorted(remaining_ids - recorded_error_chapters):
        error_entries.append(
            FailureErrorEntry(
                source="missing",
                chapter_id=chapter_id,
                stream=stream,
                error="Missing from provider output",
            )
        )

    partial_output_file_id = (
        await store_lines(
            context, store, as_async_iter(encode_translation_record(record) for record in salvaged.values())
        )
        if salvaged
        else None
    )
    error_file_id = await _store_error_entries(context, store, error_entries)
    new_request_file_id = await store_lines(context, store, build_requests(completed_ids))

    attempt_num = _next_attempt_num(failures)
    summary = (
        f"Archived attempt {attempt_num}: salvaged {len(salvaged)} chapter(s), retrying {len(remaining_ids)} chapter(s)"
    )
    await context.db.execute(
        insert(TranslationTaskFailure).values(
            task_id=context.task.task_id,
            attempt_num=attempt_num,
            request_file_id=old_request_file_id,
            partial_output_file_id=partial_output_file_id,
            error_file_id=error_file_id,
            provider_batch_id=old_provider_batch_id,
            provider_output_id=old_provider_output_id,
            error=summary,
        )
    )
    if on_salvaged is not None and salvaged:
        await on_salvaged(context.db, tuple(salvaged.values()))
    logger.info(
        "Batch recovery prepared retry task_id=%s attempt=%s salvaged=%s remaining=%s",
        context.task.task_id,
        attempt_num,
        len(salvaged),
        len(remaining_ids),
    )
    return TaskUpdate(
        request_file_id=new_request_file_id,
        provider_batch_id=None,
        provider_output_id=None,
    )
