"""Not audited and not used in prod; kept for local/eval use (maintenance may lag, may be removed unless reused for sync runs)."""

import asyncio
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta

from pydantic import TypeAdapter
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.translations.actions import filter_memories, load_inputs, prune_memories, translate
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
    register_steps,
)
from src.translations.actions.common.batch_recovery import plan_batch_retry
from src.translations.actions.execution.runner import StepOutcome, ready_next_task, run_claimed_step
from src.translations.models import TranslationTask
from src.translations.types import ActionName, TranslationTaskStatus


@dataclass(frozen=True)
class _Step:
    callback: ActionCallback[StepDecision]
    step_name: str
    expect: TranslationTaskStatus
    during: TranslationTaskStatus
    finish: TranslationTaskStatus
    next_step: str | None
    duration: timedelta
    interval_seconds: int
    soft_fail: TranslationTaskStatus | None


def _to_step(action_callback: ActionCallback) -> ActionCallback[StepDecision]:
    async def run(context: ActionTaskContext) -> StepDecision:
        result = await action_callback(context)
        return result if isinstance(result, StepSoftFail) else "advance"

    return run


def _to_poll_step(poll_callback: ActionCallback[bool]) -> ActionCallback[StepDecision]:
    async def run(context: ActionTaskContext) -> StepDecision:
        return "advance" if await poll_callback(context) else "pending"

    return run


class AsyncActionCallbacks(ActionCallbacks):
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        callbacks_dict: Mapping[ActionName, ActionCallbacks],
        semaphore: asyncio.Semaphore,
    ) -> None:
        self._session_factory = session_factory
        self._callbacks_dict = callbacks_dict
        self._semaphore = semaphore
        self._registered: list[_Step] = []
        self._index_by_name: dict[str, int] = {}
        self._steps: list[ActionStep] = []
        self._retry_planner: RetryPlanner | None = None

    def register(self, spec: ActionStepSpec) -> ActionTask:
        match spec:
            case PollSpec():
                if spec.interval_seconds <= 0:
                    raise ValueError("interval_seconds must be positive")
                callback: ActionCallback[StepDecision] = _to_poll_step(spec.callback)
                next_step: str | None = spec.next_step
                interval_seconds = spec.interval_seconds
                soft_fail: TranslationTaskStatus | None = None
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
        if spec.step_name in self._index_by_name:
            raise ValueError(f"Duplicate action step name {spec.step_name!r}")
        if any(step.expect == spec.expect for step in self._steps):
            raise ValueError(f"Duplicate action step for expect status {spec.expect}")
        step = _Step(
            callback,
            spec.step_name,
            spec.expect,
            spec.during,
            spec.finish,
            next_step,
            timedelta(seconds=spec.lease_seconds),
            interval_seconds,
            soft_fail,
        )
        index = len(self._registered)
        self._registered.append(step)
        self._index_by_name[spec.step_name] = index

        async def dispatch(task_id: uuid.UUID, *, delay: timedelta | None = None) -> None:
            if delay is not None:
                await asyncio.sleep(max(delay, timedelta(0)).total_seconds())
            await self._run_from(index, task_id)

        self._steps.append(ActionStep(spec.expect, spec.during, spec.finish, dispatch))

        async def run_once(task_id: uuid.UUID) -> None:
            await self._claim_and_run(step, task_id)

        return run_once

    async def _claim_and_run(self, step: _Step, task_id: uuid.UUID) -> StepOutcome:
        return await run_claimed_step(
            self._session_factory,
            task_id,
            step.callback,
            expect=step.expect,
            during=step.during,
            finish=step.finish,
            duration=step.duration,
            interval_seconds=step.interval_seconds,
            step_name=step.step_name,
            soft_fail=step.soft_fail,
        )

    async def _run_from(self, index: int, task_id: uuid.UUID) -> None:
        while index < len(self._registered):
            step = self._registered[index]
            async with self._semaphore:
                outcome = await self._claim_and_run(step, task_id)
            if outcome in ("unclaimed", "soft_failed"):
                return
            if outcome == "pending":
                await asyncio.sleep(step.interval_seconds)
                continue
            if step.next_step is None:
                break
            index = self._index_by_name[step.next_step]
        await self.exitpoint(task_id)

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
        await self._run_from(0, x)

    async def exitpoint(self, x: uuid.UUID) -> None:
        ready = await ready_next_task(self._session_factory, x)
        if ready is None:
            return
        next_task_id, next_action = ready
        await self._callbacks_dict[TypeAdapter(ActionName).validate_python(next_action)].entrypoint(next_task_id)


_ACTION_SPECS: tuple[tuple[ActionName, tuple[ActionStepSpec, ...], RetryPlanner], ...] = (
    ("load_inputs", load_inputs.STEPS, load_inputs.plan_retry),
    ("filter_memories", filter_memories.STEPS, filter_memories.plan_retry),
    ("prune_memories", prune_memories.STEPS, plan_batch_retry),
    ("translate", translate.STEPS, plan_batch_retry),
)


def build_async_registry(
    session_factory: async_sessionmaker[AsyncSession], *, max_concurrent_steps: int = 4
) -> dict[ActionName, ActionCallbacks]:
    if max_concurrent_steps <= 0:
        raise ValueError("max_concurrent_steps must be positive")
    registry: dict[ActionName, ActionCallbacks] = {}
    semaphore = asyncio.Semaphore(max_concurrent_steps)
    for name, steps, retry_planner in _ACTION_SPECS:
        callbacks = AsyncActionCallbacks(session_factory, registry, semaphore)
        register_steps(callbacks, steps, retry_planner=retry_planner)
        registry[name] = callbacks
    return registry
