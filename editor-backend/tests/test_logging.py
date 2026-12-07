import inspect
import logging
import sys

import httpx2
import pytest
from fastapi import HTTPException
from taskiq import TaskiqEvents

from src.jobs.broker import make_jobs_broker
from src.logging_config import configure_logging
from src.main import create_app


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


async def test_api_logs_5xx_http_exceptions_with_cause_and_skips_4xx(caplog: pytest.LogCaptureFixture) -> None:
    app = create_app()

    @app.get("/_test-503")
    async def fail_503() -> None:
        try:
            raise RuntimeError("upstream broker down")
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail="Service unavailable") from exc

    @app.get("/_test-404")
    async def fail_404() -> None:
        raise HTTPException(status_code=404, detail="Not found")

    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://testserver") as client:
        with caplog.at_level(logging.ERROR, logger="src.main"):
            resp_404 = await client.get("/_test-404")
            resp_503 = await client.get("/_test-503")

    assert resp_404.status_code == 404
    assert resp_503.status_code == 503
    assert len(caplog.records) == 1
    record = caplog.records[0]
    assert "HTTP 503 GET /_test-503: Service unavailable" in record.getMessage()
    assert isinstance(record.exc_info, tuple)
    assert isinstance(record.exc_info[1], RuntimeError)
    assert str(record.exc_info[1]) == "upstream broker down"
