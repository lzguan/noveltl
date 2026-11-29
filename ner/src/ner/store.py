import json
import uuid
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, cast

import sqlalchemy as sa
from psycopg.errors import UniqueViolation
from pydantic import ValidationError
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ner.models import NerBatch, NerItem
from ner.params import ModelName
from ner.schemas import BatchControlState, BatchStatus, BatchStatusResponse, NerItemResult, NerLabel, TerminalItemStatus


class BatchNotFoundError(Exception):
    pass


class BatchConflictError(Exception):
    pass


class BatchValidationError(Exception):
    pass


@dataclass(frozen=True)
class ClaimedItem:
    batch_id: uuid.UUID
    seq: int
    item_id: str
    model_name: ModelName
    params: dict[str, Any]
    text: str


@dataclass(frozen=True)
class ItemResultUpdate:
    batch_id: uuid.UUID
    seq: int
    status: Literal["done", "failed"]
    labels: list[dict[str, Any]] | None
    warnings: list[str] | None
    error: str | None


def _derive_batch_status(
    state: BatchControlState,
    *,
    pending: int,
    running: int,
    done: int,
    failed: int,
    cancelled: int,
) -> BatchStatus:
    if pending == 0 and running == 0 and cancelled == 0:
        return "completed"
    if state == "cancelled":
        return "running" if running > 0 else "cancelled"
    if state == "paused":
        return "running" if running > 0 else "paused"
    if running > 0 or done > 0 or failed > 0:
        return "running"
    return "queued"


async def check_db_ready(db: AsyncSession) -> None:
    await db.execute(text("SELECT 1"))


async def get_batch_status(db: AsyncSession, batch_id: uuid.UUID) -> BatchStatusResponse | None:
    batch = (await db.execute(select(NerBatch).where(NerBatch.batch_id == batch_id))).scalar_one_or_none()
    if batch is None:
        return None

    rows = (
        await db.execute(
            select(NerItem.status, func.count()).where(NerItem.batch_id == batch_id).group_by(NerItem.status)
        )
    ).all()
    counts = {row[0]: row[1] for row in rows}
    raw_pending = counts.get("pending", 0)
    running = counts.get("running", 0)
    done = counts.get("done", 0)
    failed = counts.get("failed", 0)

    state = cast(BatchControlState, batch.state)
    if state == "cancelled":
        cancelled = raw_pending
        pending = 0
    else:
        cancelled = 0
        pending = raw_pending

    derived_status = _derive_batch_status(
        state,
        pending=pending,
        running=running,
        done=done,
        failed=failed,
        cancelled=cancelled,
    )
    return BatchStatusResponse(
        batch_id=batch.batch_id,
        status=derived_status,
        pending=pending,
        running=running,
        done=done,
        failed=failed,
        cancelled=cancelled,
        total=batch.total,
        created_at=batch.created_at,
        updated_at=batch.updated_at,
    )


async def ingest_batch_jsonl(
    db: AsyncSession,
    lines: AsyncIterator[str],
    *,
    idempotency_key: str | None = None,
) -> tuple[uuid.UUID, BatchStatus, int]:
    from ner.schemas import NerBatchItemInput

    if idempotency_key is not None:
        existing = (
            await db.execute(select(NerBatch).where(NerBatch.idempotency_key == idempotency_key))
        ).scalar_one_or_none()
        if existing is not None:
            status_resp = await get_batch_status(db, existing.batch_id)
            assert status_resp is not None
            return status_resp.batch_id, status_resp.status, status_resp.total

    try:
        batch = NerBatch(idempotency_key=idempotency_key, state="active", total=0)
        db.add(batch)
        await db.flush()
        batch_id = batch.batch_id

        conn = await db.connection()
        raw_conn = await conn.get_raw_connection()
        driver_conn = raw_conn.driver_connection
        if driver_conn is None:
            raise RuntimeError("Underlying psycopg connection is unavailable.")

        seq = 0
        async with (
            driver_conn.cursor() as cur,
            cur.copy("COPY ner_items (batch_id, seq, item_id, model_name, params, text) FROM STDIN") as copy,
        ):
            async for line_num, raw_line in _enumerate_async(lines, start=1):
                stripped = raw_line.strip()
                if not stripped:
                    continue
                try:
                    item = NerBatchItemInput.model_validate_json(stripped)
                except ValidationError as exc:
                    raise BatchValidationError(f"Line {line_num}: {exc}") from exc
                seq += 1
                await copy.write_row(
                    (
                        batch_id,
                        seq,
                        item.id,
                        item.model_name,
                        json.dumps(item.params),
                        item.text,
                    )
                )

        if seq == 0:
            raise BatchValidationError("Batch stream contained no items.")

        await db.execute(update(NerBatch).where(NerBatch.batch_id == batch_id).values(total=seq, updated_at=func.now()))
        await db.commit()
        return batch_id, "queued", seq
    except IntegrityError as exc:
        await db.rollback()
        orig = exc.orig
        constraint = getattr(getattr(orig, "diag", None), "constraint_name", None)
        if (
            idempotency_key is not None
            and isinstance(orig, UniqueViolation)
            and constraint != "uq_ner_items_batch_item_id"
        ):
            existing = (
                await db.execute(select(NerBatch).where(NerBatch.idempotency_key == idempotency_key))
            ).scalar_one_or_none()
            if existing is not None:
                status_resp = await get_batch_status(db, existing.batch_id)
                assert status_resp is not None
                return status_resp.batch_id, status_resp.status, status_resp.total
        raise BatchValidationError("Duplicate item id within batch.") from exc
    except UniqueViolation as exc:
        await db.rollback()
        constraint = getattr(getattr(exc, "diag", None), "constraint_name", None)
        if idempotency_key is not None and constraint != "uq_ner_items_batch_item_id":
            existing = (
                await db.execute(select(NerBatch).where(NerBatch.idempotency_key == idempotency_key))
            ).scalar_one_or_none()
            if existing is not None:
                status_resp = await get_batch_status(db, existing.batch_id)
                assert status_resp is not None
                return status_resp.batch_id, status_resp.status, status_resp.total
        raise BatchValidationError("Duplicate item id within batch.") from exc
    except Exception:
        await db.rollback()
        raise


async def _enumerate_async(lines: AsyncIterator[str], *, start: int = 1) -> AsyncIterator[tuple[int, str]]:
    idx = start
    async for line in lines:
        yield idx, line
        idx += 1


async def pause_batch(db: AsyncSession, batch_id: uuid.UUID) -> BatchStatusResponse:
    batch = (await db.execute(select(NerBatch).where(NerBatch.batch_id == batch_id))).scalar_one_or_none()
    if batch is None:
        raise BatchNotFoundError("Batch not found")
    if batch.state == "cancelled":
        raise BatchConflictError("Cannot pause a cancelled batch")
    if batch.state == "active":
        await db.execute(
            update(NerBatch)
            .where(NerBatch.batch_id == batch_id, NerBatch.state == "active")
            .values(state="paused", updated_at=func.now())
        )
        await db.commit()
    status_resp = await get_batch_status(db, batch_id)
    assert status_resp is not None
    return status_resp


async def resume_batch(db: AsyncSession, batch_id: uuid.UUID) -> BatchStatusResponse:
    batch = (await db.execute(select(NerBatch).where(NerBatch.batch_id == batch_id))).scalar_one_or_none()
    if batch is None:
        raise BatchNotFoundError("Batch not found")
    if batch.state == "cancelled":
        raise BatchConflictError("Cannot resume a cancelled batch")
    if batch.state == "paused":
        await db.execute(
            update(NerBatch)
            .where(NerBatch.batch_id == batch_id, NerBatch.state == "paused")
            .values(state="active", updated_at=func.now())
        )
        await db.commit()
    status_resp = await get_batch_status(db, batch_id)
    assert status_resp is not None
    return status_resp


async def cancel_batch(db: AsyncSession, batch_id: uuid.UUID) -> BatchStatusResponse:
    batch = (await db.execute(select(NerBatch).where(NerBatch.batch_id == batch_id))).scalar_one_or_none()
    if batch is None:
        raise BatchNotFoundError("Batch not found")
    if batch.state != "cancelled":
        await db.execute(
            update(NerBatch)
            .where(NerBatch.batch_id == batch_id, NerBatch.state != "cancelled")
            .values(state="cancelled", updated_at=func.now())
        )
        await db.commit()
    status_resp = await get_batch_status(db, batch_id)
    assert status_resp is not None
    return status_resp


async def delete_batch(db: AsyncSession, batch_id: uuid.UUID) -> None:
    running_exists = (
        select(sa.literal(1))
        .select_from(NerItem)
        .where(NerItem.batch_id == batch_id, NerItem.status == "running")
        .exists()
    )
    result = await db.execute(
        delete(NerBatch).where(NerBatch.batch_id == batch_id, ~running_exists).returning(NerBatch.batch_id)
    )
    deleted_id = result.scalar_one_or_none()
    if deleted_id is not None:
        await db.commit()
        return

    still_exists = (
        await db.execute(select(NerBatch.batch_id).where(NerBatch.batch_id == batch_id))
    ).scalar_one_or_none()
    if still_exists is None:
        raise BatchNotFoundError("Batch not found")
    raise BatchConflictError("Cannot delete a batch while items are running")


async def fetch_contiguous_results_page(
    db: AsyncSession,
    batch_id: uuid.UUID,
    *,
    after_seq: int = 0,
    limit: int = 200,
) -> list[NerItemResult]:
    batch_state = (await db.execute(select(NerBatch.state).where(NerBatch.batch_id == batch_id))).scalar_one_or_none()
    if batch_state is None:
        raise BatchNotFoundError("Batch not found")

    unfinished_statuses = ("running",) if batch_state == "cancelled" else ("pending", "running")
    min_unfinished_seq = (
        await db.execute(
            select(func.min(NerItem.seq)).where(
                NerItem.batch_id == batch_id,
                NerItem.status.in_(unfinished_statuses),
            )
        )
    ).scalar_one_or_none()

    stmt = (
        select(
            NerItem.seq,
            NerItem.item_id,
            NerItem.status,
            NerItem.labels,
            NerItem.warnings,
            NerItem.error,
        )
        .where(NerItem.batch_id == batch_id, NerItem.seq > after_seq)
        .order_by(NerItem.seq.asc())
        .limit(limit)
    )
    if min_unfinished_seq is not None:
        stmt = stmt.where(NerItem.seq < min_unfinished_seq)

    rows = (await db.execute(stmt)).all()
    results: list[NerItemResult] = []
    for seq, item_id, raw_status, raw_labels, raw_warnings, error in rows:
        item_status: TerminalItemStatus = (
            "cancelled"
            if (raw_status == "pending" and batch_state == "cancelled")
            else cast(TerminalItemStatus, raw_status)
        )
        labels = [NerLabel.model_validate(lbl) for lbl in (raw_labels or [])] if item_status == "done" else []
        warnings = list(raw_warnings or []) if item_status == "done" else []
        results.append(
            NerItemResult(
                seq=seq,
                id=item_id,
                status=item_status,
                labels=labels,
                warnings=warnings,
                error=error if item_status == "failed" else None,
            )
        )
    return results


async def recover_running_items(db: AsyncSession) -> int:
    result = await db.execute(
        update(NerItem)
        .where(NerItem.status == "running")
        .values(status="pending", updated_at=func.now())
        .returning(NerItem.seq)
    )
    count = len(result.all())
    await db.commit()
    return count


async def claim_next_pending_slice(
    db: AsyncSession,
    *,
    claim_size: int,
) -> tuple[ModelName, list[ClaimedItem]] | None:
    model_name_row = (
        await db.execute(
            select(NerItem.model_name)
            .join(NerBatch, NerBatch.batch_id == NerItem.batch_id)
            .where(NerItem.status == "pending", NerBatch.state == "active")
            .order_by(NerItem.created_at.asc(), NerItem.batch_id.asc(), NerItem.seq.asc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if model_name_row is None:
        return None

    model_name = cast(ModelName, model_name_row)
    claim_sql = text(
        """
        WITH candidates AS (
            SELECT i.batch_id, i.seq
            FROM ner_items AS i
            JOIN ner_batches AS b ON b.batch_id = i.batch_id
            WHERE i.status = 'pending'
              AND i.model_name = :model_name
              AND b.state = 'active'
            ORDER BY i.created_at ASC, i.batch_id ASC, i.seq ASC
            LIMIT :claim_size
        )
        UPDATE ner_items AS target
        SET status = 'running',
            updated_at = now()
        FROM candidates
        WHERE target.batch_id = candidates.batch_id
          AND target.seq = candidates.seq
          AND target.status = 'pending'
        RETURNING target.batch_id, target.seq, target.item_id, target.model_name, target.params, target.text
        """
    )
    rows = (await db.execute(claim_sql, {"model_name": model_name, "claim_size": claim_size})).all()
    await db.commit()
    if not rows:
        return None

    claimed = [
        ClaimedItem(
            batch_id=row[0],
            seq=int(row[1]),
            item_id=str(row[2]),
            model_name=cast(ModelName, row[3]),
            params=dict(row[4]),
            text=str(row[5]),
        )
        for row in rows
    ]
    claimed.sort(key=lambda item: (item.batch_id, item.seq))
    return model_name, claimed


async def commit_item_results(db: AsyncSession, updates: Sequence[ItemResultUpdate]) -> None:
    if not updates:
        return

    update_sql = text(
        """
        UPDATE ner_items AS target
        SET status     = v.status,
            labels     = v.labels,
            warnings   = v.warnings,
            error      = v.error,
            updated_at = now()
        FROM unnest(
            CAST(:batch_ids AS uuid[]),
            CAST(:seqs AS integer[]),
            CAST(:statuses AS text[]),
            CAST(:labels AS jsonb[]),
            CAST(:warnings AS jsonb[]),
            CAST(:errors AS text[])
        ) AS v(batch_id, seq, status, labels, warnings, error)
        WHERE target.batch_id = v.batch_id
          AND target.seq = v.seq
          AND target.status = 'running'
        """
    )
    await db.execute(
        update_sql,
        {
            "batch_ids": [item.batch_id for item in updates],
            "seqs": [item.seq for item in updates],
            "statuses": [item.status for item in updates],
            "labels": [json.dumps(item.labels) if item.labels is not None else None for item in updates],
            "warnings": [json.dumps(item.warnings) if item.warnings is not None else None for item in updates],
            "errors": [item.error[:2000] if item.error is not None else None for item in updates],
        },
    )
    await db.commit()


async def cleanup_expired_batches(db: AsyncSession, *, ttl_seconds: int) -> int:
    cutoff = datetime.now(UTC) - timedelta(seconds=ttl_seconds)
    cleanup_sql = text(
        """
        DELETE FROM ner_batches AS b
        WHERE NOT EXISTS (
            SELECT 1 FROM ner_items AS i
            WHERE i.batch_id = b.batch_id AND i.status = 'running'
        )
          AND (
              b.state = 'cancelled'
              OR NOT EXISTS (
                  SELECT 1 FROM ner_items AS i
                  WHERE i.batch_id = b.batch_id AND i.status = 'pending'
              )
          )
          AND COALESCE(
              (SELECT MAX(i.updated_at) FROM ner_items AS i WHERE i.batch_id = b.batch_id),
              b.updated_at
          ) < :cutoff
        RETURNING b.batch_id
        """
    )
    rows = (await db.execute(cleanup_sql, {"cutoff": cutoff})).all()
    await db.commit()
    return len(rows)
