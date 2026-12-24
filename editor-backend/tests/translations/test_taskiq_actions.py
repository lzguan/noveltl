import os
import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from redis.asyncio import Redis
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from taskiq import InMemoryBroker, ScheduledTask, ScheduleSource
from taskiq_redis import ListRedisScheduleSource

from src.files.models import StoredFile
from src.translations.actions.actions import (
    ActionTaskContext,
    FinalStepSpec,
    PollSpec,
    RetryPlan,
    StepSoftFail,
    StepSpec,
    TaskUpdate,
    register_steps,
)
from src.translations.actions.common.task_updates import apply_task_update, write_task_update
from src.translations.actions.execution.taskiq_actions import TaskiqActionCallbacks
from src.translations.models import TranslationTask
from src.translations.types import TranslationTaskStatus as State
from tests.translations.test_claims import next_task_id, task_id  # noqa: F401  fixtures


def _unused_retry(task: TranslationTask) -> RetryPlan:
    return RetryPlan(status=State.READY)


class RecordingSource(ScheduleSource):
    def __init__(self) -> None:
        self.added: list[ScheduledTask] = []

    async def get_schedules(self) -> list[ScheduledTask]:
        return []

    async def add_schedule(self, schedule: ScheduledTask) -> None:
        self.added.append(schedule)


@pytest.fixture
async def broker(
    testing_async_session_local: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> AsyncGenerator[InMemoryBroker]:
    monkeypatch.setattr(
        "src.translations.actions.execution.taskiq_actions.get_taskiq_session_local",
        lambda: testing_async_session_local,
    )
    # Kicks run the task in place, so a chain completes before kiq returns.
    broker = InMemoryBroker(await_inplace=True)
    await broker.startup()
    try:
        yield broker
    finally:
        await broker.shutdown()


async def _seed_stored_file(session_local: async_sessionmaker[AsyncSession], key: str) -> UUID:
    async with session_local.begin() as db:
        stored = StoredFile(
            storage_name="test",
            bucket="test",
            object_key=key,
            content_type="application/jsonl",
            byte_size=1,
            sha256="0" * 64,
        )
        db.add(stored)
        await db.flush()
        return stored.file_id


async def test_wrapper_commits_before_running_next_step(
    task_id: UUID,  # noqa: F811
    broker: InMemoryBroker,
    testing_async_session_local: async_sessionmaker[AsyncSession],
) -> None:
    callbacks = TaskiqActionCallbacks(broker, RecordingSource(), {})
    calls = []
    output_file_id = await _seed_stored_file(testing_async_session_local, "translations/committed.jsonl")

    @apply_task_update
    async def first(context: ActionTaskContext) -> TaskUpdate:
        return TaskUpdate(output_file_id=output_file_id)

    async def second(context: ActionTaskContext) -> None:
        assert context.task.output_file_id == output_file_id
        calls.append(context.task.task_id)

    register_steps(
        callbacks,
        (
            StepSpec(
                first,
                step_name="test.first",
                expect=State.READY,
                during=State.PREPARING,
                finish=State.PREPARED,
                next_step="test.second",
            ),
            FinalStepSpec(
                second,
                step_name="test.second",
                expect=State.PREPARED,
                during=State.FINALIZING,
            ),
        ),
        retry_planner=_unused_retry,
    )

    await callbacks.entrypoint(task_id)
    await callbacks.entrypoint(task_id)
    assert calls == [task_id]
    async with testing_async_session_local() as db:
        task = await db.get(TranslationTask, task_id)
        assert task is not None
        assert task.status == State.COMPLETE and task.claim_token is None


async def test_step_routing_skips_recovery_on_normal_path_and_rejoins_from_recovering(
    task_id: UUID,  # noqa: F811
    broker: InMemoryBroker,
    testing_async_session_local: async_sessionmaker[AsyncSession],
) -> None:
    callbacks = TaskiqActionCallbacks(broker, RecordingSource(), {})
    executed: list[str] = []

    async def prepare(context: ActionTaskContext) -> None:
        executed.append("prepare")

    async def finish(context: ActionTaskContext) -> None:
        executed.append("finish")

    async def recover(context: ActionTaskContext) -> None:
        executed.append("recover")

    register_steps(
        callbacks,
        (
            StepSpec(
                prepare,
                step_name="test.route.prepare",
                expect=State.READY,
                during=State.PREPARING,
                finish=State.PREPARED,
                next_step="test.route.finish",
            ),
            FinalStepSpec(
                finish,
                step_name="test.route.finish",
                expect=State.PREPARED,
                during=State.FINALIZING,
            ),
            StepSpec(
                recover,
                step_name="test.route.recover",
                expect=State.RECOVERING,
                during=State.RECOVERING,
                finish=State.PREPARED,
                next_step="test.route.finish",
            ),
        ),
        retry_planner=_unused_retry,
    )

    await callbacks.entrypoint(task_id)
    assert executed == ["prepare", "finish"]

    executed.clear()
    async with testing_async_session_local.begin() as db:
        await db.execute(
            update(TranslationTask).where(TranslationTask.task_id == task_id).values(status=State.RECOVERING)
        )
    recover_step = callbacks.resume_step(State.RECOVERING)
    assert recover_step is not None
    await recover_step.dispatch(task_id)
    assert executed == ["recover", "finish"]
    async with testing_async_session_local() as db:
        task = await db.get(TranslationTask, task_id)
        assert task is not None and task.status == State.COMPLETE


def test_register_steps_validates_explicit_transitions(broker: InMemoryBroker) -> None:
    async def noop(context: ActionTaskContext) -> None:
        pass

    with pytest.raises(ValueError, match="unknown next step"):
        register_steps(
            TaskiqActionCallbacks(broker, RecordingSource(), {}),
            (
                StepSpec(
                    noop,
                    step_name="a",
                    expect=State.READY,
                    during=State.PREPARING,
                    finish=State.PREPARED,
                    next_step="missing",
                ),
            ),
            retry_planner=_unused_retry,
        )

    with pytest.raises(ValueError, match="expects"):
        register_steps(
            TaskiqActionCallbacks(broker, RecordingSource(), {}),
            (
                StepSpec(
                    noop,
                    step_name="a",
                    expect=State.READY,
                    during=State.PREPARING,
                    finish=State.PREPARED,
                    next_step="b",
                ),
                FinalStepSpec(
                    noop,
                    step_name="b",
                    expect=State.PROCESSING,
                    during=State.FINALIZING,
                ),
            ),
            retry_planner=_unused_retry,
        )

    with pytest.raises(ValueError, match="soft-fails"):
        register_steps(
            TaskiqActionCallbacks(broker, RecordingSource(), {}),
            (
                FinalStepSpec(
                    noop,
                    step_name="a",
                    expect=State.READY,
                    during=State.FINALIZING,
                    soft_fail=State.RECOVERING,
                ),
            ),
            retry_planner=_unused_retry,
        )


async def test_step_starts_without_a_connection_and_reads_release_theirs(
    task_id: UUID,  # noqa: F811
    broker: InMemoryBroker,
    testing_async_session_local: async_sessionmaker[AsyncSession],
) -> None:
    # Steps await providers and the object store; the session must not hold a
    # connection (or an open transaction) across that I/O.
    callbacks = TaskiqActionCallbacks(broker, RecordingSource(), {})
    observed: list[bool] = []
    output_file_id = await _seed_stored_file(testing_async_session_local, "translations/staged.jsonl")

    @apply_task_update
    async def step(context: ActionTaskContext) -> TaskUpdate:
        observed.append(context.db.in_transaction())
        await context.db.scalar(select(func.clock_timestamp()))
        observed.append(context.db.in_transaction())
        await context.db.commit()
        observed.append(context.db.in_transaction())
        return TaskUpdate(output_file_id=output_file_id)

    register_steps(
        callbacks,
        (FinalStepSpec(step, step_name="test.release", expect=State.READY, during=State.PREPARING),),
        retry_planner=_unused_retry,
    )

    await callbacks.entrypoint(task_id)
    assert observed == [False, True, False]


async def test_wrapper_failure_rolls_back_and_blocks_retry(
    task_id: UUID,  # noqa: F811
    broker: InMemoryBroker,
    testing_async_session_local: async_sessionmaker[AsyncSession],
) -> None:
    callbacks = TaskiqActionCallbacks(broker, RecordingSource(), {})
    calls = []
    output_file_id = await _seed_stored_file(testing_async_session_local, "translations/rolled-back.jsonl")

    async def failing(context: ActionTaskContext) -> None:
        calls.append(context.task.task_id)
        await write_task_update(context, TaskUpdate(output_file_id=output_file_id))
        raise ValueError("failed preparation")

    register_steps(
        callbacks,
        (FinalStepSpec(failing, step_name="test.failing", expect=State.READY, during=State.PREPARING),),
        retry_planner=_unused_retry,
    )

    # A worker logs a step's exception; the task row records it.
    await callbacks.entrypoint(task_id)
    await callbacks.entrypoint(task_id)
    assert calls == [task_id]
    async with testing_async_session_local() as db:
        task = await db.get(TranslationTask, task_id)
        assert task is not None
        assert task.output_file_id is None and task.status == State.PREPARING
        assert task.failed_at is not None and task.error == "failed preparation"


async def test_pending_poll_is_scheduled_after_its_interval_instead_of_kicked(
    task_id: UUID,  # noqa: F811
    broker: InMemoryBroker,
    testing_async_session_local: async_sessionmaker[AsyncSession],
) -> None:
    source = RecordingSource()
    callbacks = TaskiqActionCallbacks(broker, source, {})
    polls = []

    async def poll(context: ActionTaskContext) -> bool:
        polls.append(context.task.task_id)
        return False

    async def done(context: ActionTaskContext) -> None:
        pass

    register_steps(
        callbacks,
        (
            PollSpec(
                poll,
                step_name="test.poll",
                expect=State.READY,
                during=State.PROCESSING,
                finish=State.PROCESSED,
                next_step="test.poll.done",
            ),
            FinalStepSpec(done, step_name="test.poll.done", expect=State.PROCESSED, during=State.FINALIZING),
        ),
        retry_planner=_unused_retry,
    )

    before = datetime.now(UTC)
    await callbacks.entrypoint(task_id)
    after = datetime.now(UTC)
    assert polls == [task_id]
    (scheduled,) = source.added
    assert scheduled.task_name == "test.poll" and scheduled.args == [str(task_id)]
    assert scheduled.time is not None
    assert before + timedelta(seconds=60) <= scheduled.time <= after + timedelta(seconds=60)
    async with testing_async_session_local() as db:
        task = await db.get(TranslationTask, task_id)
        assert task is not None and task.status == State.READY and task.next_poll_at is not None


async def test_recovery_dispatch_sends_due_polls_at_once_and_schedules_later_ones(
    task_id: UUID,  # noqa: F811
    broker: InMemoryBroker,
    testing_async_session_local: async_sessionmaker[AsyncSession],
) -> None:
    source = RecordingSource()
    callbacks = TaskiqActionCallbacks(broker, source, {})
    polls = []

    async def poll(context: ActionTaskContext) -> bool:
        polls.append(context.task.task_id)
        return True

    async def done(context: ActionTaskContext) -> None:
        pass

    register_steps(
        callbacks,
        (
            PollSpec(
                poll,
                step_name="test.recover",
                expect=State.READY,
                during=State.PROCESSING,
                finish=State.PROCESSED,
                next_step="test.recover.done",
            ),
            FinalStepSpec(done, step_name="test.recover.done", expect=State.PROCESSED, during=State.FINALIZING),
        ),
        retry_planner=_unused_retry,
    )

    step = callbacks.resume_step(State.READY)
    assert step is not None
    await step.dispatch(task_id, delay=timedelta(minutes=5))
    assert polls == [] and len(source.added) == 1
    await step.dispatch(task_id, delay=timedelta(seconds=-1))
    assert polls == [task_id] and len(source.added) == 1


async def test_exitpoint_starts_the_next_action_after_committing_it_ready(
    task_id: UUID,  # noqa: F811
    next_task_id: UUID,  # noqa: F811
    broker: InMemoryBroker,
    testing_async_session_local: async_sessionmaker[AsyncSession],
) -> None:
    started: list[UUID] = []

    class NextAction(TaskiqActionCallbacks):
        async def entrypoint(self, x: UUID) -> None:
            async with testing_async_session_local() as db:
                task = await db.get(TranslationTask, x)
                assert task is not None and task.status == State.READY
            started.append(x)
            if len(started) == 1:
                raise ConnectionError("broker unavailable")

    callbacks = TaskiqActionCallbacks(
        broker, RecordingSource(), {"prune_memories": NextAction(broker, RecordingSource(), {})}
    )
    async with testing_async_session_local.begin() as db:
        await db.execute(
            update(TranslationTask).where(TranslationTask.task_id == task_id).values(status=State.COMPLETE)
        )
    with pytest.raises(ConnectionError, match="broker unavailable"):
        await callbacks.exitpoint(task_id)
    await callbacks.exitpoint(task_id)
    assert started == [next_task_id, next_task_id]


async def test_exitpoint_does_not_advance_ineligible_tasks(
    task_id: UUID,  # noqa: F811
    next_task_id: UUID,  # noqa: F811
    broker: InMemoryBroker,
    testing_async_session_local: async_sessionmaker[AsyncSession],
) -> None:
    callbacks = TaskiqActionCallbacks(broker, RecordingSource(), {})
    for current_status, next_status, failed in (
        (State.FINALIZING, State.WAITING, False),
        (State.COMPLETE, State.PREPARING, False),
        (State.COMPLETE, State.COMPLETE, False),
        (State.COMPLETE, State.WAITING, True),
    ):
        async with testing_async_session_local.begin() as db:
            await db.execute(
                update(TranslationTask).where(TranslationTask.task_id == task_id).values(status=current_status)
            )
            await db.execute(
                update(TranslationTask)
                .where(TranslationTask.task_id == next_task_id)
                .values(status=next_status, failed_at=func.clock_timestamp() if failed else None)
            )
        await callbacks.exitpoint(task_id)
        async with testing_async_session_local() as db:
            task = await db.get(TranslationTask, next_task_id)
            assert task is not None and task.status == next_status
            assert (task.failed_at is not None) == failed


async def test_soft_fail_commits_writes_transitions_status_and_skips_exitpoint(
    task_id: UUID,  # noqa: F811
    next_task_id: UUID,  # noqa: F811
    broker: InMemoryBroker,
    testing_async_session_local: async_sessionmaker[AsyncSession],
) -> None:
    callbacks = TaskiqActionCallbacks(broker, RecordingSource(), {})
    output_file_id = await _seed_stored_file(testing_async_session_local, "translations/soft-fail-write.jsonl")

    async def finalize(context: ActionTaskContext) -> StepSoftFail:
        await write_task_update(context, TaskUpdate(output_file_id=output_file_id))
        return StepSoftFail(error="1 chapter failed")

    async def recover(context: ActionTaskContext) -> None:
        pass

    register_steps(
        callbacks,
        (
            FinalStepSpec(
                finalize,
                step_name="test.soft_fail.finalize",
                expect=State.READY,
                during=State.FINALIZING,
                soft_fail=State.RECOVERING,
            ),
            StepSpec(
                recover,
                step_name="test.soft_fail.recover",
                expect=State.RECOVERING,
                during=State.RECOVERING,
                finish=State.READY,
                next_step="test.soft_fail.finalize",
            ),
        ),
        retry_planner=_unused_retry,
    )

    await callbacks.entrypoint(task_id)
    async with testing_async_session_local() as db:
        task = await db.get(TranslationTask, task_id)
        next_task = await db.get(TranslationTask, next_task_id)
        assert task is not None and next_task is not None
        assert task.status == State.RECOVERING
        assert task.failed_at is not None and task.error == "1 chapter failed"
        assert task.claim_token is None and task.claim_expires_at is None
        assert task.output_file_id == output_file_id
        assert next_task.status == State.WAITING


async def test_soft_fail_without_configured_status_rolls_back_and_fails_claim(
    task_id: UUID,  # noqa: F811
    broker: InMemoryBroker,
    testing_async_session_local: async_sessionmaker[AsyncSession],
) -> None:
    callbacks = TaskiqActionCallbacks(broker, RecordingSource(), {})
    output_file_id = await _seed_stored_file(testing_async_session_local, "translations/unconfigured-soft-fail.jsonl")

    async def misconfigured(context: ActionTaskContext) -> StepSoftFail:
        await write_task_update(context, TaskUpdate(output_file_id=output_file_id))
        return StepSoftFail(error="unexpected soft fail")

    register_steps(
        callbacks,
        (
            FinalStepSpec(
                misconfigured,
                step_name="test.soft_fail.unconfigured",
                expect=State.READY,
                during=State.FINALIZING,
            ),
        ),
        retry_planner=_unused_retry,
    )

    await callbacks.entrypoint(task_id)
    async with testing_async_session_local() as db:
        task = await db.get(TranslationTask, task_id)
        assert task is not None
        assert task.status == State.FINALIZING
        assert task.failed_at is not None and task.error is not None and "soft_fail" in task.error
        assert task.output_file_id is None


@pytest.fixture
def test_redis_url() -> str:
    host, port = os.getenv("EDITOR_TEST_REDIS_HOST"), os.getenv("EDITOR_TEST_REDIS_PORT")
    if not host or not port:
        pytest.skip("EDITOR_TEST_REDIS_HOST and EDITOR_TEST_REDIS_PORT are not set")
    return f"redis://{host}:{port}/0"


async def test_schedule_source_rereads_past_minutes_on_every_reload(test_redis_url: str) -> None:
    # The list source buckets one-off schedules by minute and a reload reads the current
    # minute. A poll scheduled into a minute after its last reload is only delivered
    # because each reload also rereads earlier buckets; an upgrade must keep that.
    prefix = f"translations-schedules-test-{uuid.uuid4()}"
    source = ListRedisScheduleSource(test_redis_url, prefix=prefix)
    await source.startup()
    try:
        assert await source.get_schedules() == []
        schedule = ScheduledTask(
            task_name="test.poll",
            labels={},
            args=["task"],
            kwargs={},
            time=datetime.now(UTC) - timedelta(minutes=2),
        )
        await source.add_schedule(schedule)
        assert [s.schedule_id for s in await source.get_schedules()] == [schedule.schedule_id]
        assert [s.schedule_id for s in await source.get_schedules()] == [schedule.schedule_id]
        await source.post_send(schedule)
        assert await source.get_schedules() == []
    finally:
        await source.shutdown()
        async with Redis.from_url(test_redis_url) as redis:
            keys = [key async for key in redis.scan_iter(f"{prefix}:*")]
            if keys:
                await redis.delete(*keys)
