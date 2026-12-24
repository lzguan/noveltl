"""Callback contracts; action implementations and worker wiring live elsewhere."""

import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Literal, Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from src.translations.models import TranslationTask
from src.translations.types import TranslationTaskStatus

UNSET = sentinel("UNSET")


@dataclass(frozen=True)
class TaskSnapshot:
    task_id: uuid.UUID
    stage_id: uuid.UUID
    batch_id: uuid.UUID
    output_file_id: uuid.UUID | None


@dataclass(frozen=True)
class TaskUpdate:
    output_file_id: uuid.UUID | None | UNSET = UNSET


@dataclass(frozen=True)
class ActionTaskContext:
    db: AsyncSession
    task: TaskSnapshot


@dataclass(frozen=True)
class StepSoftFail:
    error: str


type ActionCallback[R = None | StepSoftFail] = Callable[[ActionTaskContext], Awaitable[R]]
type StepDecision = Literal["advance", "pending"] | StepSoftFail
type ActionTask = Callable[[uuid.UUID], Awaitable[None]]


class StepDispatcher(Protocol):
    def __call__(self, task_id: uuid.UUID, *, delay: timedelta | None = None) -> Awaitable[None]: ...


@dataclass(frozen=True)
class ActionStep:
    expect: TranslationTaskStatus
    during: TranslationTaskStatus
    finish: TranslationTaskStatus
    dispatch: StepDispatcher


@dataclass(frozen=True)
class RetryPlan:
    status: TranslationTaskStatus
    clear_output_file: bool = False
    clear_next_poll: bool = False


type RetryPlanner = Callable[[TranslationTask], RetryPlan]


type NonCompleteTaskStatus = Literal[
    TranslationTaskStatus.WAITING,
    TranslationTaskStatus.READY,
    TranslationTaskStatus.PREPARING,
    TranslationTaskStatus.PREPARED,
    TranslationTaskStatus.SUBMITTING,
    TranslationTaskStatus.PROCESSING,
    TranslationTaskStatus.PROCESSED,
    TranslationTaskStatus.COLLECTING,
    TranslationTaskStatus.COLLECTED,
    TranslationTaskStatus.FINALIZING,
    TranslationTaskStatus.RECOVERING,
]


@dataclass(frozen=True)
class StepSpec:
    callback: ActionCallback
    step_name: str
    expect: NonCompleteTaskStatus
    during: NonCompleteTaskStatus
    finish: NonCompleteTaskStatus
    next_step: str
    lease_seconds: int = 300
    soft_fail: NonCompleteTaskStatus | None = None


@dataclass(frozen=True)
class PollSpec:
    callback: ActionCallback[bool]
    step_name: str
    expect: NonCompleteTaskStatus
    during: NonCompleteTaskStatus
    finish: NonCompleteTaskStatus
    next_step: str
    interval_seconds: int = 60
    lease_seconds: int = 300


@dataclass(frozen=True)
class FinalStepSpec:
    callback: ActionCallback
    step_name: str
    expect: NonCompleteTaskStatus
    during: NonCompleteTaskStatus
    lease_seconds: int = 300
    finish: Literal[TranslationTaskStatus.COMPLETE] = TranslationTaskStatus.COMPLETE
    soft_fail: NonCompleteTaskStatus | None = None


type ActionStepSpec = StepSpec | PollSpec | FinalStepSpec


class ActionCallbacks(Protocol):
    async def entrypoint(self, x: uuid.UUID) -> None: ...

    def resume_step(self, state: TranslationTaskStatus) -> ActionStep | None: ...

    def register(self, spec: ActionStepSpec) -> ActionTask: ...

    def register_retry(self, planner: RetryPlanner) -> None: ...

    def plan_retry(self, task: TranslationTask) -> RetryPlan: ...


def register_steps(
    callbacks: ActionCallbacks,
    steps: Sequence[ActionStepSpec],
    *,
    retry_planner: RetryPlanner,
) -> tuple[ActionTask, ...]:
    by_name: dict[str, ActionStepSpec] = {}
    for step in steps:
        if step.step_name in by_name:
            raise ValueError(f"Duplicate action step name {step.step_name!r}")
        by_name[step.step_name] = step
    expected_states = {step.expect for step in steps}
    for step in steps:
        if isinstance(step, (StepSpec, FinalStepSpec)) and step.soft_fail is not None:
            if step.soft_fail not in expected_states:
                raise ValueError(
                    f"Step {step.step_name!r} soft-fails to {step.soft_fail.value!r} but no step expects that status"
                )
        if isinstance(step, FinalStepSpec):
            continue
        target = by_name.get(step.next_step)
        if target is None:
            raise ValueError(f"Step {step.step_name!r} references unknown next step {step.next_step!r}")
        if target.expect != step.finish:
            raise ValueError(
                f"Step {step.step_name!r} finishes at {step.finish.value!r} but next step {target.step_name!r} "
                f"expects {target.expect.value!r}"
            )

    registered = tuple(callbacks.register(step) for step in steps)
    callbacks.register_retry(retry_planner)
    return registered
