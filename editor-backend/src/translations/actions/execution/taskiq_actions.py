import logging
import time
import uuid
from collections.abc import Callable, Coroutine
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
    ActionTask,
    ActionTaskContext,
    PollCallback,
)
from src.translations.actions.execution.runner import ready_next_task, run_claimed_step
from src.translations.types import ActionName, TranslationTaskStatus


@lru_cache(maxsize=1)
def get_taskiq_session_local() -> async_sessionmaker[AsyncSession]:
    engine = create_async_engine(database_settings.DB_URL, pool_size=6, max_overflow=6, pool_pre_ping=True)
    return async_sessionmaker(engine, autoflush=False, expire_on_commit=False)


logger = logging.getLogger(__name__)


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
        self._steps: list[ActionStep] = []
        self._callbacks_dict = callbacks_dict

    def new_func(
        self,
        *,
        expect: TranslationTaskStatus,
        during: TranslationTaskStatus,
        finish: TranslationTaskStatus,
        lease_seconds: int = 300,
        name: str | None = None,
    ) -> Callable[[ActionCallback], ActionTask]:
        def decorate(f: ActionCallback) -> ActionTask:
            async def run(context: ActionTaskContext) -> bool:
                await f(context)
                return True

            return self._register(
                run,
                name=name if name is not None else f"{f.__module__}.{f.__qualname__}",
                expect=expect,
                during=during,
                finish=finish,
                lease_seconds=lease_seconds,
            )

        return decorate

    def new_poll(
        self,
        *,
        expect: TranslationTaskStatus,
        during: TranslationTaskStatus,
        finish: TranslationTaskStatus,
        interval_seconds: int = 60,
        lease_seconds: int = 300,
        name: str | None = None,
    ) -> Callable[[PollCallback], ActionTask]:
        if interval_seconds <= 0:
            raise ValueError("interval_seconds must be positive")

        def decorate(f: PollCallback) -> ActionTask:
            return self._register(
                f,
                name=name if name is not None else f"{f.__module__}.{f.__qualname__}",
                expect=expect,
                during=during,
                finish=finish,
                lease_seconds=lease_seconds,
                interval_seconds=interval_seconds,
            )

        return decorate

    def _register(
        self,
        f: PollCallback,
        *,
        name: str,
        expect: TranslationTaskStatus,
        during: TranslationTaskStatus,
        finish: TranslationTaskStatus,
        lease_seconds: int,
        interval_seconds: int = 60,
    ) -> ActionTask:
        if lease_seconds <= 0:
            raise ValueError("lease_seconds must be positive")
        duration = timedelta(seconds=lease_seconds)
        idx = len(self._intermediate)

        async def run_step(x: uuid.UUID) -> None:
            started_at = time.monotonic()
            outcome = await run_claimed_step(
                get_taskiq_session_local(),
                x,
                f,
                expect=expect,
                during=during,
                finish=finish,
                duration=duration,
                interval_seconds=interval_seconds,
            )
            elapsed = time.monotonic() - started_at
            if outcome == "unclaimed":
                logger.debug("Translation step unclaimed step=%s task_id=%s", name, x)
                return
            if outcome == "pending":
                logger.debug(
                    "Translation step pending step=%s task_id=%s retry_in=%ss elapsed=%.1fs",
                    name,
                    x,
                    interval_seconds,
                    elapsed,
                )
                await dispatch(x, delay=timedelta(seconds=interval_seconds))
            else:
                logger.info(
                    "Translation step completed step=%s task_id=%s status=%s elapsed=%.1fs",
                    name,
                    x,
                    finish.value,
                    elapsed,
                )
                if idx + 1 < len(self._intermediate):
                    await self._intermediate[idx + 1].kiq(str(x))
                else:
                    await self.exitpoint(x)

        # Messages carry the task ID as a string; the payload must be JSON.
        @self.broker.task(task_name=name)
        async def taskiq_task(task_id: str) -> None:
            await run_step(uuid.UUID(task_id))

        self._intermediate.append(taskiq_task)

        async def dispatch(task_id: uuid.UUID, *, delay: timedelta | None = None) -> None:
            # A deadline already passed means the gate is open; send at once.
            if delay is None or delay <= timedelta(0):
                await taskiq_task.kiq(str(task_id))
            else:
                # Never earlier than the deadline: the poll gate drops an early message.
                await taskiq_task.schedule_by_time(self.schedule_source, datetime.now(UTC) + delay, str(task_id))

        self._steps.append(ActionStep(expect, during, finish, dispatch))
        return run_step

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
