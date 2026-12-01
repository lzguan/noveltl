import json
import logging
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from pydantic import ValidationError
from sqlalchemy import case, func, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.autolabels.constants import AutoLabelProgress, AutoLabelRunStatus, NerSyncStatus
from src.autolabels.exceptions import EnqueueFailedException
from src.autolabels.models import AutoLabel, AutoLabelRun
from src.autolabels.ner.client import NerClient
from src.autolabels.ner.dispatch import AutoLabelRunDispatcher
from src.autolabels.ner.exceptions import (
    NerBatchConflictError,
    NerBatchNotFoundError,
    NerRequestError,
    NerUnavailableError,
    NerValidationError,
)
from src.autolabels.ner.schemas import NerBatchItemPayload, NerItemResult
from src.labels.schemas import LabelBase
from src.novels.models import ChapterContent

logger = logging.getLogger(__name__)

SUBMIT_PAGE_SIZE = 500
SYNC_CHUNK_SIZE = 100
RUN_CLAIM_DURATION = timedelta(minutes=2)
INITIAL_SYNC_DELAY = timedelta(seconds=2)
SYNC_POLL_DELAY = timedelta(seconds=5)
SYNC_ERROR_RETRY_DELAY = timedelta(seconds=15)

_IN_PROGRESS_ITEM_STATUSES = (AutoLabelProgress.PENDING, AutoLabelProgress.PROCESSING)


class AutoLabelRunClaimLostError(Exception):
    pass


@dataclass(frozen=True)
class _ClaimedRun:
    run_id: uuid.UUID
    claim_token: uuid.UUID
    status: AutoLabelRunStatus
    model_name: str
    model_params: dict[str, Any]
    ner_batch_id: uuid.UUID | None
    ner_last_seq: int
    ner_attempt: int


@dataclass(frozen=True)
class _SyncedItemUpdate:
    auto_label_id: uuid.UUID
    status: AutoLabelProgress
    data: list[dict[str, Any]] | None
    message: str | None


async def claim_autolabel_run(
    db: AsyncSession,
    run_id: uuid.UUID,
    *,
    expected_status: NerSyncStatus,
    lease_duration: timedelta = RUN_CLAIM_DURATION,
) -> _ClaimedRun | None:
    token = uuid.uuid4()
    now = func.clock_timestamp()
    row = (
        await db.execute(
            update(AutoLabelRun)
            .where(
                AutoLabelRun.run_id == run_id,
                AutoLabelRun.ner_sync_status == expected_status,
                or_(AutoLabelRun.claim_token.is_(None), AutoLabelRun.claim_expires_at <= now),
            )
            .values(
                claim_token=token,
                claim_expires_at=now + lease_duration,
                updated_at=now,
            )
            .returning(
                AutoLabelRun.run_id,
                AutoLabelRun.status,
                AutoLabelRun.model_name,
                AutoLabelRun.model_params,
                AutoLabelRun.ner_batch_id,
                AutoLabelRun.ner_last_seq,
                AutoLabelRun.ner_attempt,
            )
        )
    ).one_or_none()
    await db.commit()
    if row is None:
        return None
    return _ClaimedRun(
        run_id=row[0],
        claim_token=token,
        status=row[1],
        model_name=row[2],
        model_params=dict(row[3]),
        ner_batch_id=row[4],
        ner_last_seq=row[5],
        ner_attempt=row[6],
    )


async def _release_claim(
    db: AsyncSession,
    run_id: uuid.UUID,
    claim_token: uuid.UUID,
    *,
    new_status: NerSyncStatus | None = None,
    run_status: AutoLabelRunStatus | None = None,
    ner_batch_id: uuid.UUID | None = None,
) -> AutoLabelRunStatus | None:
    now = func.clock_timestamp()
    values: dict[str, Any] = {
        "claim_token": None,
        "claim_expires_at": None,
        "updated_at": now,
    }
    if new_status is not None:
        values["ner_sync_status"] = case(
            (AutoLabelRun.status == AutoLabelRunStatus.CANCELLED, NerSyncStatus.DONE.value),
            else_=new_status.value,
        )
    if run_status is not None:
        values["status"] = case(
            (AutoLabelRun.status == AutoLabelRunStatus.CANCELLED, AutoLabelRun.status),
            else_=run_status.value,
        )
    if ner_batch_id is not None:
        values["ner_batch_id"] = ner_batch_id

    current_status = (
        await db.execute(
            update(AutoLabelRun)
            .where(AutoLabelRun.run_id == run_id, AutoLabelRun.claim_token == claim_token)
            .values(**values)
            .returning(AutoLabelRun.status)
        )
    ).scalar_one_or_none()
    return current_status


def _convert_result_item(item: NerItemResult) -> _SyncedItemUpdate | None:
    try:
        auto_label_id = uuid.UUID(item.id)
    except ValueError:
        logger.warning("Ignoring NER result with non-UUID item id=%r seq=%s", item.id, item.seq)
        return None

    if item.status == "done":
        try:
            labels = [
                LabelBase(
                    label_entity_group=label.entity_group,
                    label_score=label.score,
                    label_word=label.word,
                    label_start=label.start,
                    label_end=label.end,
                    label_dirty=False,
                ).model_dump(mode="json")
                for label in item.labels
            ]
        except ValidationError as exc:
            return _SyncedItemUpdate(
                auto_label_id=auto_label_id,
                status=AutoLabelProgress.FAILED,
                data=None,
                message=f"Invalid label returned by NER service: {exc}"[:2000],
            )
        warning_message = "; ".join(item.warnings)[:2000] if item.warnings else None
        return _SyncedItemUpdate(
            auto_label_id=auto_label_id,
            status=AutoLabelProgress.DONE,
            data=labels,
            message=warning_message,
        )

    if item.status == "cancelled":
        return _SyncedItemUpdate(
            auto_label_id=auto_label_id,
            status=AutoLabelProgress.FAILED,
            data=None,
            message="NER batch was cancelled.",
        )

    return _SyncedItemUpdate(
        auto_label_id=auto_label_id,
        status=AutoLabelProgress.FAILED,
        data=None,
        message=(item.error or "NER inference failed.")[:2000],
    )


async def _iter_pending_items(
    session_factory: async_sessionmaker[AsyncSession],
    run_id: uuid.UUID,
    *,
    page_size: int = SUBMIT_PAGE_SIZE,
) -> AsyncIterator[tuple[uuid.UUID, str]]:
    after_id: uuid.UUID | None = None
    while True:
        stmt = (
            select(AutoLabel.auto_label_id, ChapterContent.chapter_content_text)
            .join(ChapterContent, ChapterContent.chapter_content_id == AutoLabel.chapter_content_id)
            .where(
                AutoLabel.run_id == run_id,
                AutoLabel.auto_label_status == AutoLabelProgress.PENDING,
            )
            .order_by(AutoLabel.auto_label_id.asc())
            .limit(page_size)
        )
        if after_id is not None:
            stmt = stmt.where(AutoLabel.auto_label_id > after_id)
        async with session_factory() as db:
            rows = (await db.execute(stmt)).all()
        if not rows:
            break
        for auto_label_id, content_text in rows:
            yield auto_label_id, content_text
        if len(rows) < page_size:
            break
        after_id = rows[-1][0]


async def _flush_synced_chunk(
    session_factory: async_sessionmaker[AsyncSession],
    run_id: uuid.UUID,
    claim_token: uuid.UUID,
    updates: list[_SyncedItemUpdate],
    *,
    last_seq: int,
    lease_duration: timedelta,
) -> None:
    async with session_factory.begin() as db:
        now = func.clock_timestamp()
        renewed = (
            await db.execute(
                update(AutoLabelRun)
                .where(AutoLabelRun.run_id == run_id, AutoLabelRun.claim_token == claim_token)
                .values(
                    ner_last_seq=func.greatest(AutoLabelRun.ner_last_seq, last_seq),
                    claim_expires_at=now + lease_duration,
                    updated_at=now,
                )
                .returning(AutoLabelRun.run_id)
            )
        ).scalar_one_or_none()
        if renewed is None:
            raise AutoLabelRunClaimLostError(f"Lost claim on autolabel run {run_id}")

        if updates:
            update_sql = text(
                """
                UPDATE auto_labels AS target
                SET auto_label_status  = v.status,
                    auto_label_data    = v.data,
                    auto_label_message = v.message,
                    updated_at         = now()
                FROM unnest(
                    CAST(:ids AS uuid[]),
                    CAST(:statuses AS text[]),
                    CAST(:data AS jsonb[]),
                    CAST(:messages AS text[])
                ) AS v(auto_label_id, status, data, message)
                WHERE target.auto_label_id = v.auto_label_id
                  AND target.run_id = :run_id
                """
            )
            await db.execute(
                update_sql,
                {
                    "run_id": run_id,
                    "ids": [item.auto_label_id for item in updates],
                    "statuses": [item.status.value for item in updates],
                    "data": [json.dumps(item.data) if item.data is not None else None for item in updates],
                    "messages": [item.message for item in updates],
                },
            )


async def _commit_synced_results(
    session_factory: async_sessionmaker[AsyncSession],
    run_id: uuid.UUID,
    claim_token: uuid.UUID,
    results: AsyncIterator[NerItemResult],
    *,
    last_seq: int,
    chunk_size: int = SYNC_CHUNK_SIZE,
    lease_duration: timedelta = RUN_CLAIM_DURATION,
) -> None:
    chunk: list[_SyncedItemUpdate] = []
    seen_seq = last_seq
    committed_seq = last_seq
    async for item in results:
        converted = _convert_result_item(item)
        if converted is not None:
            chunk.append(converted)
        seen_seq = item.seq
        if len(chunk) >= chunk_size:
            await _flush_synced_chunk(
                session_factory,
                run_id,
                claim_token,
                chunk,
                last_seq=seen_seq,
                lease_duration=lease_duration,
            )
            committed_seq = seen_seq
            chunk.clear()
    if chunk or seen_seq > committed_seq:
        await _flush_synced_chunk(
            session_factory,
            run_id,
            claim_token,
            chunk,
            last_seq=seen_seq,
            lease_duration=lease_duration,
        )


async def submit_autolabel_run(
    session_factory: async_sessionmaker[AsyncSession],
    ner_client: NerClient,
    dispatcher: AutoLabelRunDispatcher,
    run_id: uuid.UUID,
    *,
    lease_duration: timedelta = RUN_CLAIM_DURATION,
    initial_sync_delay: timedelta | None = INITIAL_SYNC_DELAY,
) -> NerSyncStatus | None:
    async with session_factory() as db:
        claimed = await claim_autolabel_run(
            db,
            run_id,
            expected_status=NerSyncStatus.PENDING,
            lease_duration=lease_duration,
        )
    if claimed is None:
        return None

    if claimed.status == AutoLabelRunStatus.PAUSED:
        async with session_factory.begin() as db:
            await _release_claim(db, run_id, claimed.claim_token)
        return NerSyncStatus.PENDING
    if claimed.status != AutoLabelRunStatus.ACTIVE:
        async with session_factory.begin() as db:
            await _release_claim(db, run_id, claimed.claim_token, new_status=NerSyncStatus.DONE)
        return NerSyncStatus.DONE

    async with session_factory() as db:
        pending_count, processing_count = (
            await db.execute(
                select(
                    func.count().filter(AutoLabel.auto_label_status == AutoLabelProgress.PENDING),
                    func.count().filter(AutoLabel.auto_label_status == AutoLabelProgress.PROCESSING),
                )
                .select_from(AutoLabel)
                .where(AutoLabel.run_id == run_id)
            )
        ).one()
    if pending_count == 0:
        if processing_count == 0:
            async with session_factory.begin() as db:
                await _release_claim(
                    db,
                    run_id,
                    claimed.claim_token,
                    new_status=NerSyncStatus.DONE,
                    run_status=AutoLabelRunStatus.COMPLETE,
                )
            return NerSyncStatus.DONE
        async with session_factory.begin() as db:
            await _release_claim(db, run_id, claimed.claim_token)
        return NerSyncStatus.PENDING

    payloads = (
        NerBatchItemPayload(
            id=str(auto_label_id),
            model_name=claimed.model_name,
            params=claimed.model_params,
            text=content_text,
        )
        async for auto_label_id, content_text in _iter_pending_items(session_factory, run_id)
    )

    try:
        created = await ner_client.create_batch(
            payloads,
            idempotency_key=f"{run_id}:{claimed.ner_attempt}",
        )
    except NerValidationError as exc:
        logger.error("NER rejected autolabel run run_id=%s: %s", run_id, exc)
        async with session_factory.begin() as db:
            await db.execute(
                update(AutoLabel)
                .where(
                    AutoLabel.run_id == run_id,
                    AutoLabel.auto_label_status == AutoLabelProgress.PENDING,
                )
                .values(
                    auto_label_status=AutoLabelProgress.FAILED,
                    auto_label_message=str(exc)[:2000],
                    updated_at=func.now(),
                )
            )
            if (
                await _release_claim(
                    db,
                    run_id,
                    claimed.claim_token,
                    new_status=NerSyncStatus.FAILED,
                    run_status=AutoLabelRunStatus.FAILED,
                )
                is None
            ):
                raise AutoLabelRunClaimLostError(f"Lost claim on autolabel run {run_id}") from None
        return NerSyncStatus.FAILED
    except (NerUnavailableError, NerRequestError) as exc:
        logger.warning("Transient NER error submitting run_id=%s: %s", run_id, exc)
        async with session_factory.begin() as db:
            await db.execute(
                update(AutoLabel)
                .where(
                    AutoLabel.run_id == run_id,
                    AutoLabel.auto_label_status == AutoLabelProgress.PENDING,
                )
                .values(
                    auto_label_message="Waiting for NER service.",
                    updated_at=func.now(),
                )
            )
            if await _release_claim(db, run_id, claimed.claim_token) is None:
                raise AutoLabelRunClaimLostError(f"Lost claim on autolabel run {run_id}") from None
        return NerSyncStatus.PENDING

    async with session_factory.begin() as db:
        await db.execute(
            update(AutoLabel)
            .where(
                AutoLabel.run_id == run_id,
                AutoLabel.auto_label_status == AutoLabelProgress.PENDING,
            )
            .values(
                auto_label_status=AutoLabelProgress.PROCESSING,
                auto_label_message="Queued in NER service.",
                updated_at=func.now(),
            )
        )
        current_status = await _release_claim(
            db,
            run_id,
            claimed.claim_token,
            new_status=NerSyncStatus.RUNNING,
            ner_batch_id=created.batch_id,
        )
        if current_status is None:
            raise AutoLabelRunClaimLostError(f"Lost claim on autolabel run {run_id}")

    if current_status == AutoLabelRunStatus.PAUSED:
        try:
            await ner_client.pause_batch(created.batch_id)
        except (NerBatchConflictError, NerBatchNotFoundError, NerUnavailableError, NerRequestError) as exc:
            logger.warning(
                "Failed to pause newly uploaded NER batch run_id=%s batch_id=%s: %s", run_id, created.batch_id, exc
            )
        return NerSyncStatus.RUNNING

    if current_status == AutoLabelRunStatus.CANCELLED:
        try:
            await ner_client.cancel_batch(created.batch_id)
        except (NerBatchConflictError, NerBatchNotFoundError, NerUnavailableError, NerRequestError) as exc:
            logger.warning(
                "Failed to cancel newly uploaded NER batch run_id=%s batch_id=%s: %s", run_id, created.batch_id, exc
            )
        return NerSyncStatus.DONE

    try:
        await dispatcher.aenqueue_sync(run_id, delay=initial_sync_delay)
    except EnqueueFailedException:
        logger.warning("Failed to schedule initial NER sync; sweeper will recover run_id=%s", run_id)
    return NerSyncStatus.RUNNING


async def sync_autolabel_run(
    session_factory: async_sessionmaker[AsyncSession],
    ner_client: NerClient,
    dispatcher: AutoLabelRunDispatcher,
    run_id: uuid.UUID,
    *,
    lease_duration: timedelta = RUN_CLAIM_DURATION,
    poll_delay: timedelta = SYNC_POLL_DELAY,
    error_retry_delay: timedelta = SYNC_ERROR_RETRY_DELAY,
) -> NerSyncStatus | None:
    async with session_factory() as db:
        claimed = await claim_autolabel_run(
            db,
            run_id,
            expected_status=NerSyncStatus.RUNNING,
            lease_duration=lease_duration,
        )
    if claimed is None:
        return None
    batch_id = claimed.ner_batch_id
    if batch_id is None:
        async with session_factory.begin() as db:
            await _release_claim(db, run_id, claimed.claim_token, new_status=NerSyncStatus.PENDING)
        return NerSyncStatus.PENDING

    if claimed.status == AutoLabelRunStatus.CANCELLED:
        async with session_factory.begin() as db:
            await db.execute(
                update(AutoLabel)
                .where(
                    AutoLabel.run_id == run_id,
                    AutoLabel.auto_label_status.in_(_IN_PROGRESS_ITEM_STATUSES),
                )
                .values(
                    auto_label_status=AutoLabelProgress.FAILED,
                    auto_label_message="Autolabel run was cancelled.",
                    updated_at=func.now(),
                )
            )
            if await _release_claim(db, run_id, claimed.claim_token, new_status=NerSyncStatus.DONE) is None:
                raise AutoLabelRunClaimLostError(f"Lost claim on autolabel run {run_id}")
        return NerSyncStatus.DONE

    try:
        await _commit_synced_results(
            session_factory,
            run_id,
            claimed.claim_token,
            ner_client.iter_batch_results(batch_id, after_seq=claimed.ner_last_seq),
            last_seq=claimed.ner_last_seq,
            lease_duration=lease_duration,
        )
    except NerBatchNotFoundError:
        logger.warning("NER batch missing/expired during sync run_id=%s batch_id=%s", run_id, batch_id)
        async with session_factory.begin() as db:
            await db.execute(
                update(AutoLabel)
                .where(
                    AutoLabel.run_id == run_id,
                    AutoLabel.auto_label_status.in_(_IN_PROGRESS_ITEM_STATUSES),
                )
                .values(
                    auto_label_status=AutoLabelProgress.FAILED,
                    auto_label_message="NER batch expired before results were synced.",
                    updated_at=func.now(),
                )
            )
            if (
                await _release_claim(
                    db,
                    run_id,
                    claimed.claim_token,
                    new_status=NerSyncStatus.FAILED,
                    run_status=AutoLabelRunStatus.FAILED,
                )
                is None
            ):
                raise AutoLabelRunClaimLostError(f"Lost claim on autolabel run {run_id}") from None
        return NerSyncStatus.FAILED
    except (NerUnavailableError, NerRequestError) as exc:
        logger.warning("Transient NER error syncing run_id=%s batch_id=%s: %s", run_id, batch_id, exc)
        async with session_factory.begin() as db:
            current_status = await _release_claim(db, run_id, claimed.claim_token)
        if current_status == AutoLabelRunStatus.ACTIVE:
            try:
                await dispatcher.aenqueue_sync(run_id, delay=error_retry_delay)
            except EnqueueFailedException:
                logger.warning("Failed to schedule NER retry sync; sweeper will recover run_id=%s", run_id)
        return NerSyncStatus.RUNNING

    async with session_factory.begin() as db:
        remaining = (
            await db.execute(
                select(func.count())
                .select_from(AutoLabel)
                .where(
                    AutoLabel.run_id == run_id,
                    AutoLabel.auto_label_status.in_(_IN_PROGRESS_ITEM_STATUSES),
                )
            )
        ).scalar_one()

        if remaining > 0:
            current_status = await _release_claim(db, run_id, claimed.claim_token)
        else:
            current_status = await _release_claim(
                db,
                run_id,
                claimed.claim_token,
                new_status=NerSyncStatus.DONE,
                run_status=AutoLabelRunStatus.COMPLETE,
            )
        if current_status is None:
            raise AutoLabelRunClaimLostError(f"Lost claim on autolabel run {run_id}")

    if remaining > 0:
        if current_status == AutoLabelRunStatus.ACTIVE:
            try:
                await dispatcher.aenqueue_sync(run_id, delay=poll_delay)
            except EnqueueFailedException:
                logger.warning("Failed to schedule next NER sync; sweeper will recover run_id=%s", run_id)
        return NerSyncStatus.RUNNING

    try:
        await ner_client.delete_batch(batch_id)
    except Exception as exc:
        logger.warning("Best-effort NER batch delete failed run_id=%s batch_id=%s: %s", run_id, batch_id, exc)

    return NerSyncStatus.DONE
