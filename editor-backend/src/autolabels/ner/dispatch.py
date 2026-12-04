import logging
import uuid
from collections.abc import Coroutine
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from taskiq.kicker import AsyncKicker

from src.autolabels.exceptions import EnqueueFailedException
from src.autolabels.ner.task_names import SUBMIT_AUTOLABEL_RUN, SYNC_AUTOLABEL_RUN
from src.jobs.broker import broker, schedule_source

logger = logging.getLogger(__name__)

_submit_autolabel_run: AsyncKicker[[str], Coroutine[Any, Any, None]] = AsyncKicker(
    task_name=SUBMIT_AUTOLABEL_RUN, broker=broker, labels={}
)
_sync_autolabel_run: AsyncKicker[[str], Coroutine[Any, Any, None]] = AsyncKicker(
    task_name=SYNC_AUTOLABEL_RUN, broker=broker, labels={}
)


class AutoLabelRunDispatcher(Protocol):
    async def aenqueue_submit(self, run_id: uuid.UUID) -> None: ...

    async def aenqueue_sync(self, run_id: uuid.UUID, *, delay: timedelta | None = None) -> None: ...


class TaskiqAutoLabelRunDispatcher:
    async def aenqueue_submit(self, run_id: uuid.UUID) -> None:
        try:
            await _submit_autolabel_run.kiq(str(run_id))
        except Exception as exc:
            logger.exception("Autolabel run submit enqueue failed run_id=%s", run_id)
            raise EnqueueFailedException(f"Autolabel submit enqueue failed: {exc}") from exc

    async def aenqueue_sync(self, run_id: uuid.UUID, *, delay: timedelta | None = None) -> None:
        try:
            if delay is None:
                await _sync_autolabel_run.kiq(str(run_id))
            else:
                await _sync_autolabel_run.schedule_by_time(
                    schedule_source,
                    datetime.now(UTC) + delay,
                    str(run_id),
                )
        except Exception as exc:
            logger.exception("Autolabel run sync enqueue failed run_id=%s delay=%s", run_id, delay)
            raise EnqueueFailedException(f"Autolabel sync enqueue failed: {exc}") from exc
