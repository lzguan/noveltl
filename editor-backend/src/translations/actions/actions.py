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
    request_file_id: uuid.UUID | None
    output_file_id: uuid.UUID | None
    provider_batch_id: str | None
    provider_output_id: str | None


@dataclass(frozen=True)
class TaskUpdate:
    request_file_id: uuid.UUID | None | UNSET = UNSET
    output_file_id: uuid.UUID | None | UNSET = UNSET
    provider_batch_id: str | None | UNSET = UNSET
    provider_output_id: str | None | UNSET = UNSET


@dataclass(frozen=True)
class ActionTaskContext:
    db: AsyncSession
    task: TaskSnapshot


type ActionCallback[R = None] = Callable[[ActionTaskContext], Awaitable[R]]
type PollCallback = Callable[[ActionTaskContext], Awaitable[bool]]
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
    clear_request_file: bool = False
    clear_output_file: bool = False
    clear_provider_batch: bool = False
    clear_provider_output: bool = False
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


@dataclass(frozen=True)
class PollSpec:
    callback: PollCallback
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
    for step in steps:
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
