import logging
import uuid
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.autolabels.constants import AutoLabelRunStatus, NerSyncStatus
from src.autolabels.models import AutoLabelRun
from src.autolabels.ner.dispatch import AutoLabelRunDispatcher

logger = logging.getLogger(__name__)

PENDING_SUBMIT_GRACE_PERIOD = timedelta(seconds=30)
RUNNING_SYNC_GRACE_PERIOD = timedelta(seconds=60)


@dataclass(frozen=True)
class AutoLabelSweepResult:
    submitted: tuple[uuid.UUID, ...]
    synced: tuple[uuid.UUID, ...]
    failed: tuple[uuid.UUID, ...]


async def find_runs_to_sweep(
    db: AsyncSession,
    *,
    pending_grace: timedelta = PENDING_SUBMIT_GRACE_PERIOD,
    running_grace: timedelta = RUNNING_SYNC_GRACE_PERIOD,
    limit: int | None = None,
) -> tuple[list[uuid.UUID], list[uuid.UUID]]:
    now = func.clock_timestamp()
    pending_query = (
        select(AutoLabelRun.run_id)
        .where(
            AutoLabelRun.ner_sync_status == NerSyncStatus.PENDING,
            AutoLabelRun.status == AutoLabelRunStatus.ACTIVE,
            or_(
                and_(AutoLabelRun.claim_token.is_(None), AutoLabelRun.updated_at <= now - pending_grace),
                AutoLabelRun.claim_expires_at <= now,
            ),
        )
        .order_by(AutoLabelRun.updated_at.asc(), AutoLabelRun.run_id.asc())
    )
    running_query = (
        select(AutoLabelRun.run_id)
        .where(
            AutoLabelRun.ner_sync_status == NerSyncStatus.RUNNING,
            AutoLabelRun.status == AutoLabelRunStatus.ACTIVE,
            or_(
                and_(AutoLabelRun.claim_token.is_(None), AutoLabelRun.updated_at <= now - running_grace),
                AutoLabelRun.claim_expires_at <= now,
            ),
        )
        .order_by(AutoLabelRun.updated_at.asc(), AutoLabelRun.run_id.asc())
    )
    if limit is not None:
        pending_query = pending_query.limit(limit)
        running_query = running_query.limit(limit)

    pending_ids = list((await db.execute(pending_query)).scalars())
    running_ids = list((await db.execute(running_query)).scalars())
    return pending_ids, running_ids


async def sweep_autolabel_runs(
    session_factory: async_sessionmaker[AsyncSession],
    dispatcher: AutoLabelRunDispatcher,
    *,
    pending_grace: timedelta = PENDING_SUBMIT_GRACE_PERIOD,
    running_grace: timedelta = RUNNING_SYNC_GRACE_PERIOD,
    limit: int | None = None,
) -> AutoLabelSweepResult:
    async with session_factory() as db:
        pending_ids, running_ids = await find_runs_to_sweep(
            db,
            pending_grace=pending_grace,
            running_grace=running_grace,
            limit=limit,
        )
    submitted: list[uuid.UUID] = []
    synced: list[uuid.UUID] = []
    failed: list[uuid.UUID] = []

    for run_id in pending_ids:
        try:
            await dispatcher.aenqueue_submit(run_id)
        except Exception:
            logger.exception("Failed to redispatch pending autolabel run run_id=%s", run_id)
            failed.append(run_id)
        else:
            submitted.append(run_id)

    for run_id in running_ids:
        try:
            await dispatcher.aenqueue_sync(run_id)
        except Exception:
            logger.exception("Failed to enqueue sync for running autolabel run run_id=%s", run_id)
            failed.append(run_id)
        else:
            synced.append(run_id)

    if submitted or synced or failed:
        logger.info(
            "Autolabel NER sweep finished submitted=%s synced=%s failed=%s",
            len(submitted),
            len(synced),
            len(failed),
        )
    return AutoLabelSweepResult(
        submitted=tuple(submitted),
        synced=tuple(synced),
        failed=tuple(failed),
    )
