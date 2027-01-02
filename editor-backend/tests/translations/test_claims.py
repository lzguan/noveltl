import asyncio
from datetime import timedelta
from typing import Literal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Session

from src.languages.models import Language
from src.novels.constants import NovelType
from src.novels.models import Novel, SourceWork
from src.translations.actions.actions import ActionTaskContext
from src.translations.actions.execution.runner import run_claimed_step
from src.translations.models import (
    TranslationBatch,
    TranslationJob,
    TranslationStage,
    TranslationTask,
    TranslationTaskAttempt,
)
from src.translations.tasks.claims import (
    POLL_GATE_SLACK,
    TranslationClaimLostError,
    claim_task,
    fail_claim,
    finish_claim,
    renew_claim,
    soft_fail_claim,
)
from src.translations.types import TranslationTaskStatus as State

DURATION = timedelta(minutes=5)


@pytest.fixture
def task_id(test_db: Session) -> UUID:
    language = Language(language_name="Chinese", language_code="zh")
    source = SourceWork(source_work_title="Claim test")
    test_db.add_all([language, source])
    test_db.flush()
    novel = Novel(
        novel_title="Claim test",
        novel_type=NovelType.ORIGINAL,
        source_work_id=source.source_work_id,
        language_code=language.language_code,
    )
    test_db.add(novel)
    test_db.flush()
    job = TranslationJob(novel_id=novel.novel_id, config={})
    test_db.add(job)
    test_db.flush()
    stage = TranslationStage(job_id=job.job_id, stage_num=0, action="translate", config={})
    batch = TranslationBatch(job_id=job.job_id, batch_num=0)
    test_db.add_all([stage, batch])
    test_db.flush()
    task = TranslationTask(stage_id=stage.stage_id, batch_id=batch.batch_id, status=State.READY)
    test_db.add(task)
    test_db.flush()
    result = task.task_id
    test_db.commit()
    return result


async def acquire(db: AsyncSession, task_id: UUID, token: UUID) -> bool:
    return await claim_task(db, task_id, token, expect=State.READY, during=State.PREPARING, duration=DURATION)


@pytest.mark.parametrize(("until_deadline", "claimable"), [(POLL_GATE_SLACK / 2, True), (POLL_GATE_SLACK * 2, False)])
async def test_poll_gate_admits_slightly_early_message_but_not_a_duplicate(
    task_id: UUID,
    testing_async_session_local: async_sessionmaker[AsyncSession],
    until_deadline: timedelta,
    claimable: bool,
) -> None:
    # Worker clocks can disagree, so a message may arrive before its deadline.
    # Admitting it within the slack window keeps the polling chain alive: a lost
    # claim returns without rescheduling. A real duplicate is far too early to
    # pass, so it still loses and the chain cannot multiply.
    async with testing_async_session_local.begin() as db:
        await db.execute(
            update(TranslationTask)
            .where(TranslationTask.task_id == task_id)
            .values(next_poll_at=func.clock_timestamp() + until_deadline)
        )
    async with testing_async_session_local.begin() as db:
        assert await acquire(db, task_id, uuid4()) is claimable


async def expire(db: AsyncSession, task_id: UUID) -> None:
    await db.execute(
        update(TranslationTask)
        .where(TranslationTask.task_id == task_id)
        .values(claim_expires_at=func.clock_timestamp() - timedelta(seconds=1))
    )


async def test_live_claim_excludes_other_worker(
    task_id: UUID, testing_async_session_local: async_sessionmaker[AsyncSession]
) -> None:
    async with testing_async_session_local.begin() as db:
        assert await acquire(db, task_id, uuid4())
    async with testing_async_session_local.begin() as db:
        assert not await acquire(db, task_id, uuid4())


@pytest.mark.parametrize("replace", [False, True])
async def test_stale_callback_writes_roll_back(
    task_id: UUID,
    testing_async_session_local: async_sessionmaker[AsyncSession],
    replace: bool,
) -> None:
    token, replacement = uuid4(), uuid4()
    async with testing_async_session_local.begin() as db:
        assert await acquire(db, task_id, token)
    async with testing_async_session_local() as stale:
        # Open the stale transaction before expiry so finish_claim must use wall-clock time.
        await stale.get(TranslationTask, task_id)
        async with testing_async_session_local.begin() as db:
            await expire(db, task_id)
            if replace:
                assert await acquire(db, task_id, replacement)
        stale.add(TranslationTaskAttempt(task_id=task_id, attempt_num=1, provider_batch_id="must not commit"))
        await stale.flush()
        with pytest.raises(TranslationClaimLostError):
            await finish_claim(stale, task_id, token, during=State.PREPARING, finish=State.PREPARED)
        await stale.rollback()
    async with testing_async_session_local.begin() as db:
        assert not await fail_claim(db, task_id, token, during=State.PREPARING, error="stale failure")
        task = await db.get(TranslationTask, task_id)
        attempt = await db.scalar(select(TranslationTaskAttempt).where(TranslationTaskAttempt.task_id == task_id))
        assert task is not None
        assert attempt is None and task.failed_at is None
        assert task.claim_token == (replacement if replace else token)


async def test_complete_claim_commits_callback_fields_and_releases(
    task_id: UUID, testing_async_session_local: async_sessionmaker[AsyncSession]
) -> None:
    token = uuid4()
    async with testing_async_session_local.begin() as db:
        assert await acquire(db, task_id, token)
    async with testing_async_session_local.begin() as db:
        db.add(TranslationTaskAttempt(task_id=task_id, attempt_num=1, provider_batch_id="provider-job"))
        await finish_claim(db, task_id, token, during=State.PREPARING, finish=State.PREPARED)
    async with testing_async_session_local.begin() as db:
        task = await db.get(TranslationTask, task_id)
        attempt = await db.scalar(select(TranslationTaskAttempt).where(TranslationTaskAttempt.task_id == task_id))
        assert task is not None and attempt is not None
        assert task.status == State.PREPARED and attempt.provider_batch_id == "provider-job"
        assert task.claim_token is None and task.claim_expires_at is None
        assert not await acquire(db, task_id, uuid4())


async def test_soft_fail_claim_commits_writes_and_transitions_or_rolls_back_when_lost(
    task_id: UUID, testing_async_session_local: async_sessionmaker[AsyncSession]
) -> None:
    token = uuid4()
    async with testing_async_session_local.begin() as db:
        assert await acquire(db, task_id, token)
    async with testing_async_session_local() as stale:
        await stale.get(TranslationTask, task_id)
        async with testing_async_session_local.begin() as db:
            await expire(db, task_id)
        stale.add(TranslationTaskAttempt(task_id=task_id, attempt_num=1, provider_batch_id="stale"))
        await stale.flush()
        with pytest.raises(TranslationClaimLostError):
            await soft_fail_claim(
                stale,
                task_id,
                token,
                during=State.PREPARING,
                finish=State.RECOVERING,
                error="stale soft fail",
            )
        await stale.rollback()

    async with testing_async_session_local.begin() as db:
        attempt = await db.scalar(select(TranslationTaskAttempt).where(TranslationTaskAttempt.task_id == task_id))
        assert attempt is None

    fresh_token = uuid4()
    async with testing_async_session_local.begin() as db:
        assert await acquire(db, task_id, fresh_token)
    async with testing_async_session_local.begin() as db:
        db.add(TranslationTaskAttempt(task_id=task_id, attempt_num=1, provider_batch_id="partial-work"))
        await soft_fail_claim(
            db,
            task_id,
            fresh_token,
            during=State.PREPARING,
            finish=State.RECOVERING,
            error="1 chapter failed",
        )

    async with testing_async_session_local.begin() as db:
        task = await db.get(TranslationTask, task_id)
        attempt = await db.scalar(select(TranslationTaskAttempt).where(TranslationTaskAttempt.task_id == task_id))
        assert task is not None and attempt is not None
        assert task.status == State.RECOVERING
        assert task.failed_at is not None and task.error == "1 chapter failed"
        assert task.claim_token is None and task.claim_expires_at is None
        assert attempt.provider_batch_id == "partial-work"


async def test_renew_claim_extends_live_lease_and_rejects_lost_or_expired_claims(
    task_id: UUID, testing_async_session_local: async_sessionmaker[AsyncSession]
) -> None:
    token = uuid4()
    async with testing_async_session_local.begin() as db:
        assert await claim_task(
            db, task_id, token, expect=State.READY, during=State.PREPARING, duration=timedelta(seconds=30)
        )
        initial = await db.get(TranslationTask, task_id)
        assert initial is not None and initial.claim_expires_at is not None
        initial_expiry = initial.claim_expires_at

    async with testing_async_session_local.begin() as db:
        assert not await renew_claim(db, task_id, uuid4(), during=State.PREPARING, duration=DURATION)
        assert await renew_claim(db, task_id, token, during=State.PREPARING, duration=DURATION)
        renewed = await db.get(TranslationTask, task_id)
        assert renewed is not None and renewed.claim_expires_at is not None
        assert renewed.claim_expires_at > initial_expiry

    async with testing_async_session_local.begin() as db:
        await expire(db, task_id)
        assert not await renew_claim(db, task_id, token, during=State.PREPARING, duration=DURATION)


async def test_run_claimed_step_renews_lease_and_cancels_when_claim_lost(
    task_id: UUID, testing_async_session_local: async_sessionmaker[AsyncSession]
) -> None:
    # Step outlives the initial lease thanks to heartbeat renewal.
    async def slow_step(_context: ActionTaskContext) -> Literal["advance"]:
        await asyncio.sleep(0.35)
        return "advance"

    outcome = await run_claimed_step(
        testing_async_session_local,
        task_id,
        slow_step,
        expect=State.READY,
        during=State.PREPARING,
        finish=State.PREPARED,
        duration=timedelta(milliseconds=200),
        interval_seconds=60,
    )
    assert outcome == "advanced"

    # Losing the claim mid-step cancels the in-flight callback immediately.
    cancelled = asyncio.Event()
    started = asyncio.Event()

    async def cancelled_step(_context: ActionTaskContext) -> Literal["advance"]:
        started.set()
        try:
            await asyncio.sleep(5)
        except asyncio.CancelledError:
            cancelled.set()
            raise
        return "advance"

    run_task = asyncio.create_task(
        run_claimed_step(
            testing_async_session_local,
            task_id,
            cancelled_step,
            expect=State.PREPARED,
            during=State.SUBMITTING,
            finish=State.PROCESSING,
            duration=timedelta(milliseconds=300),
            interval_seconds=60,
        )
    )
    await started.wait()
    async with testing_async_session_local.begin() as db:
        await db.execute(
            update(TranslationTask)
            .where(TranslationTask.task_id == task_id)
            .values(claim_token=None, claim_expires_at=None, failed_at=func.clock_timestamp(), error="cancelled")
        )
    with pytest.raises(TranslationClaimLostError):
        await run_task
    assert cancelled.is_set()


@pytest.fixture
def next_task_id(task_id: UUID, test_db: Session) -> UUID:
    current = test_db.get(TranslationTask, task_id)
    assert current is not None
    stage = test_db.get(TranslationStage, current.stage_id)
    assert stage is not None
    next_stage = TranslationStage(job_id=stage.job_id, stage_num=1, action="prune_memories", config={})
    test_db.add(next_stage)
    test_db.flush()
    task = TranslationTask(stage_id=next_stage.stage_id, batch_id=current.batch_id, status=State.WAITING)
    test_db.add(task)
    test_db.flush()
    result = task.task_id
    test_db.commit()
    return result
