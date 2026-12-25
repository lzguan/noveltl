import logging
import time
import uuid
from collections.abc import Coroutine
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any

from pydantic import TypeAdapter
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from taskiq import AsyncBroker, AsyncTaskiqDecoratedTask, ScheduleSource

from src.config import database_settings
from src.translations.actions.actions import (
    ActionCallback,
    ActionCallbacks,
    ActionStep,
    ActionStepSpec,
    ActionTask,
    ActionTaskContext,
    FinalStepSpec,
    PollSpec,
    RetryPlan,
    RetryPlanner,
    StepDecision,
    StepSoftFail,
    StepSpec,
)
from src.translations.actions.execution.runner import ready_next_task, run_claimed_step
from src.translations.models import TranslationTask
from src.translations.types import ActionName, TranslationTaskStatus


@lru_cache(maxsize=1)
def get_taskiq_session_local() -> async_sessionmaker[AsyncSession]:
    engine = create_async_engine(database_settings.DB_URL, pool_size=16, max_overflow=8, pool_pre_ping=True)
    return async_sessionmaker(engine, autoflush=False, expire_on_commit=False)


logger = logging.getLogger(__name__)


def _to_step(action_callback: ActionCallback) -> ActionCallback[StepDecision]:
    async def run(context: ActionTaskContext) -> StepDecision:
        result = await action_callback(context)
        return result if isinstance(result, StepSoftFail) else "advance"

    return run


def _to_poll_step(poll_callback: ActionCallback[bool]) -> ActionCallback[StepDecision]:
    async def run(context: ActionTaskContext) -> StepDecision:
        return "advance" if await poll_callback(context) else "pending"

    return run


class TaskiqActionCallbacks(ActionCallbacks):
    def __init__(
        self,
        broker: AsyncBroker,
        schedule_source: ScheduleSource,
        callbacks_dict: dict[ActionName, ActionCallbacks],
    ) -> None:
        self.broker = broker
        self.schedule_source = schedule_source
        self._intermediate: list[AsyncTaskiqDecoratedTask[..., Coroutine[Any, Any, None]]] = []
        self._tasks_by_name: dict[str, AsyncTaskiqDecoratedTask[..., Coroutine[Any, Any, None]]] = {}
        self._steps: list[ActionStep] = []
        self._retry_planner: RetryPlanner | None = None
        self._callbacks_dict = callbacks_dict

    def register(self, spec: ActionStepSpec) -> ActionTask:
        match spec:
            case PollSpec():
                if spec.interval_seconds <= 0:
                    raise ValueError("interval_seconds must be positive")
                callback: ActionCallback[StepDecision] = _to_poll_step(spec.callback)
                next_step = spec.next_step
                interval_seconds = spec.interval_seconds
                soft_fail = None
            case StepSpec():
                callback = _to_step(spec.callback)
                next_step = spec.next_step
                interval_seconds = 60
                soft_fail = spec.soft_fail
            case FinalStepSpec():
                callback = _to_step(spec.callback)
                next_step = None
                interval_seconds = 60
                soft_fail = spec.soft_fail

        if spec.lease_seconds <= 0:
            raise ValueError("lease_seconds must be positive")
        if spec.step_name in self._tasks_by_name:
            raise ValueError(f"Duplicate action step name {spec.step_name!r}")
        if any(step.expect == spec.expect for step in self._steps):
            raise ValueError(f"Duplicate action step for expect status {spec.expect}")
        duration = timedelta(seconds=spec.lease_seconds)

        async def run_step(x: uuid.UUID) -> None:
            started_at = time.monotonic()
            outcome = await run_claimed_step(
                get_taskiq_session_local(),
                x,
                callback,
                expect=spec.expect,
                during=spec.during,
                finish=spec.finish,
                duration=duration,
                interval_seconds=interval_seconds,
                step_name=spec.step_name,
                soft_fail=soft_fail,
            )
            elapsed = time.monotonic() - started_at
            if outcome == "unclaimed":
                logger.debug("Translation step unclaimed step=%s task_id=%s", spec.step_name, x)
                return
            if outcome == "soft_failed":
                logger.warning(
                    "Translation step soft-failed step=%s task_id=%s status=%s elapsed=%.1fs",
                    spec.step_name,
                    x,
                    soft_fail.value if soft_fail is not None else "unknown",
                    elapsed,
                )
                return
            if outcome == "pending":
                logger.debug(
                    "Translation step pending step=%s task_id=%s retry_in=%ss elapsed=%.1fs",
                    spec.step_name,
                    x,
                    interval_seconds,
                    elapsed,
                )
                await dispatch(x, delay=timedelta(seconds=interval_seconds))
            else:
                logger.info(
                    "Translation step completed step=%s task_id=%s status=%s elapsed=%.1fs",
                    spec.step_name,
                    x,
                    spec.finish.value,
                    elapsed,
                )
                if next_step is not None:
                    await self._tasks_by_name[next_step].kiq(str(x))
                else:
                    await self.exitpoint(x)

        # Messages carry the task ID as a string; the payload must be JSON.
        @self.broker.task(task_name=spec.step_name)
        async def taskiq_task(task_id: str) -> None:
            await run_step(uuid.UUID(task_id))

        self._intermediate.append(taskiq_task)
        self._tasks_by_name[spec.step_name] = taskiq_task

        async def dispatch(task_id: uuid.UUID, *, delay: timedelta | None = None) -> None:
            # A deadline already passed means the gate is open; send at once.
            if delay is None or delay <= timedelta(0):
                await taskiq_task.kiq(str(task_id))
            else:
                # Never earlier than the deadline: the poll gate drops an early message.
                await taskiq_task.schedule_by_time(self.schedule_source, datetime.now(UTC) + delay, str(task_id))

        self._steps.append(ActionStep(spec.expect, spec.during, spec.finish, dispatch))
        return run_step

    def register_retry(self, planner: RetryPlanner) -> None:
        self._retry_planner = planner

    def plan_retry(self, task: TranslationTask) -> RetryPlan:
        if self._retry_planner is None:
            raise ValueError("No retry planner registered for action")
        return self._retry_planner(task)

    def resume_step(self, state: TranslationTaskStatus) -> ActionStep | None:
        if state == TranslationTaskStatus.COMPLETE:
            return None
        if state == TranslationTaskStatus.WAITING and self._steps:
            return self._steps[0]
        # Prefer the next step at a boundary, e.g. PROCESSING selects polling.
        for step in self._steps:
            if step.expect == state:
                return step
        for step in self._steps:
            if step.during == state:
                return step
        raise ValueError(f"No registered action step for state {state}")

    async def entrypoint(self, x: uuid.UUID) -> None:
        if self._intermediate:
            await self._intermediate[0].kiq(str(x))
        else:
            await self.exitpoint(x)

    async def exitpoint(self, x: uuid.UUID) -> None:
        ready = await ready_next_task(get_taskiq_session_local(), x)
        if ready is None:
            return
        next_task_id, next_action = ready
        logger.info(
            "Translation stage handoff completed_task_id=%s next_task_id=%s next_action=%s",
            x,
            next_task_id,
            next_action,
        )
        # A failed dispatch leaves the task READY so exitpoint can be retried.
        next_callbacks = self._callbacks_dict[TypeAdapter(ActionName).validate_python(next_action)]
        await next_callbacks.entrypoint(next_task_id)
