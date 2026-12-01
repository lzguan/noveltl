import logging
import uuid

from src.autolabels.ner.client import NerClient
from src.autolabels.ner.dispatch import TaskiqAutoLabelRunDispatcher
from src.autolabels.ner.processing import AutoLabelRunClaimLostError, submit_autolabel_run, sync_autolabel_run
from src.autolabels.ner.sweeper import sweep_autolabel_runs
from src.autolabels.ner.task_names import (
    SUBMIT_AUTOLABEL_RUN,
    SWEEP_AUTOLABEL_RUNS,
    SYNC_AUTOLABEL_RUN,
)
from src.database import AsyncSessionLocal
from src.jobs.broker import broker
from src.models import Base  # noqa: F401  registers every mapper for the worker process

logger = logging.getLogger(__name__)

SWEEP_AUTOLABEL_RUNS_CRON = "* * * * *"


@broker.task(task_name=SUBMIT_AUTOLABEL_RUN)
async def submit_autolabel_run_task(run_id: str) -> None:
    ner_client = NerClient()
    dispatcher = TaskiqAutoLabelRunDispatcher()
    async with AsyncSessionLocal() as db:
        try:
            await submit_autolabel_run(db, ner_client, dispatcher, uuid.UUID(run_id))
        except AutoLabelRunClaimLostError:
            logger.warning("Autolabel submit claim lost run_id=%s", run_id)


@broker.task(task_name=SYNC_AUTOLABEL_RUN)
async def sync_autolabel_run_task(run_id: str) -> None:
    ner_client = NerClient()
    dispatcher = TaskiqAutoLabelRunDispatcher()
    async with AsyncSessionLocal() as db:
        try:
            await sync_autolabel_run(db, ner_client, dispatcher, uuid.UUID(run_id))
        except AutoLabelRunClaimLostError:
            logger.warning("Autolabel sync claim lost run_id=%s", run_id)


@broker.task(
    task_name=SWEEP_AUTOLABEL_RUNS,
    schedule=[{"cron": SWEEP_AUTOLABEL_RUNS_CRON}],
)
async def sweep_autolabel_runs_task() -> None:
    dispatcher = TaskiqAutoLabelRunDispatcher()
    async with AsyncSessionLocal() as db:
        await sweep_autolabel_runs(db, dispatcher)
