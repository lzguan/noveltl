"""Worker-side task registration; imports the runner implementation."""

import logging
import time
from uuid import UUID

from src.filters.celery_app import app
from src.filters.schemas import runner_input_adapter
from src.filters.task_names import RUN_RUNNER_TASK
from src.filters.worker.tasks import run_runner

logger = logging.getLogger(__name__)


@app.task(name=RUN_RUNNER_TASK, soft_time_limit=600, time_limit=660)
def run_runner_task(job_id: str, payload: dict[str, object]) -> None:
    runner_input = runner_input_adapter.validate_python(payload)
    started_at = time.monotonic()
    logger.info("Filter runner started job_id=%s runner=%s", job_id, runner_input.runner_name)
    try:
        run_runner(UUID(job_id), runner_input)
    except Exception:
        logger.exception(
            "Filter runner failed job_id=%s runner=%s elapsed=%.1fs",
            job_id,
            runner_input.runner_name,
            time.monotonic() - started_at,
        )
        raise
    logger.info(
        "Filter runner completed job_id=%s runner=%s elapsed=%.1fs",
        job_id,
        runner_input.runner_name,
        time.monotonic() - started_at,
    )
