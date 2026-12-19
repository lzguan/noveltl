from src.database import AsyncSessionLocal
from src.jobs.broker import broker
from src.memory.agent.dispatch.taskiq_dispatcher import TaskiqMemoryAgentDispatcher
from src.memory.agent.sweeper import sweep_memory_jobs
from src.memory.agent.task_names import SWEEP_MEMORY_JOBS
from src.models import Base  # noqa: F401  registers every mapper for the worker process

SWEEP_MEMORY_JOBS_CRON = "* * * * *"


@broker.task(
    task_name=SWEEP_MEMORY_JOBS,
    schedule=[{"cron": SWEEP_MEMORY_JOBS_CRON}],
)
async def sweep_memory_jobs_task() -> None:
    dispatcher = TaskiqMemoryAgentDispatcher()
    await sweep_memory_jobs(AsyncSessionLocal, dispatcher)
