import inspect
import logging
import sys

from taskiq import TaskiqEvents

from src.jobs.broker import make_jobs_broker
from src.logging_config import configure_logging


async def test_worker_startup_configures_stdout_logging_without_duplicates() -> None:
    root = logging.getLogger()
    saved_handlers = list(root.handlers)
    saved_level = root.level
    httpcore_logger = logging.getLogger("httpcore")
    saved_httpcore_level = httpcore_logger.level
    try:
        root.handlers = [handler for handler in root.handlers if type(handler) is not logging.StreamHandler]
        root.setLevel(logging.WARNING)
        httpcore_logger.setLevel(logging.NOTSET)

        broker = make_jobs_broker("redis://localhost:6379/5", "test-logging")
        handlers = broker.event_handlers[TaskiqEvents.WORKER_STARTUP]
        assert handlers
        for startup_handler in handlers:
            maybe_coro = startup_handler(broker.state)
            if inspect.isawaitable(maybe_coro):
                await maybe_coro
        configure_logging("INFO")

        stream_handlers = [handler for handler in root.handlers if type(handler) is logging.StreamHandler]
        assert len(stream_handlers) == 1
        assert stream_handlers[0].stream is sys.stdout
        assert root.level == logging.INFO
        assert httpcore_logger.level == logging.WARNING
    finally:
        root.handlers = saved_handlers
        root.setLevel(saved_level)
        httpcore_logger.setLevel(saved_httpcore_level)
