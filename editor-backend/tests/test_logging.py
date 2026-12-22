import inspect
import logging
import sys
import uuid

import httpx2
import logfire
import pytest
from fastapi import HTTPException
from logfire.testing import CaptureLogfire
from taskiq import TaskiqEvents

from src.config import LogSettings
from src.jobs.broker import make_jobs_broker
from src.logging_config import configure_logging, set_span_attributes, span
from src.main import create_app


async def test_worker_startup_configures_stdout_logging_without_duplicates() -> None:
    root = logging.getLogger()
    saved_handlers = list(root.handlers)
    saved_level = root.level
    httpcore_logger = logging.getLogger("httpcore")
    saved_httpcore_level = httpcore_logger.level
    try:
        root.handlers = [
            handler
            for handler in root.handlers
            if type(handler) is not logging.StreamHandler and not isinstance(handler, logfire.LogfireLoggingHandler)
        ]
        root.setLevel(logging.WARNING)
        httpcore_logger.setLevel(logging.NOTSET)

        broker = make_jobs_broker("redis://localhost:6379/5", "test-logging")
        handlers = broker.event_handlers[TaskiqEvents.WORKER_STARTUP]
        assert handlers
        for startup_handler in handlers:
            maybe_coro = startup_handler(broker.state)
            if inspect.isawaitable(maybe_coro):
                await maybe_coro
        assert logfire.DEFAULT_LOGFIRE_INSTANCE.config.service_name == "test-logging-worker"
        configure_logging("INFO")

        stream_handlers = [handler for handler in root.handlers if type(handler) is logging.StreamHandler]
        assert len(stream_handlers) == 1
        assert stream_handlers[0].stream is sys.stdout
        logfire_handlers = [handler for handler in root.handlers if isinstance(handler, logfire.LogfireLoggingHandler)]
        assert len(logfire_handlers) == 1
        assert root.level == logging.INFO
        assert httpcore_logger.level == logging.WARNING
    finally:
        root.handlers = saved_handlers
        root.setLevel(saved_level)
        httpcore_logger.setLevel(saved_httpcore_level)


def test_log_settings_strips_and_coerces_blank_logfire_values() -> None:
    settings = LogSettings.model_validate(
        {
            "LOGFIRE_TOKEN": "   ",
            "LOGFIRE_ENVIRONMENT": "  production  ",
            "LOGFIRE_SERVICE_NAME": "",
        }
    )
    assert settings.LOGFIRE_TOKEN is None
    assert settings.LOGFIRE_ENVIRONMENT == "production"
    assert settings.LOGFIRE_SERVICE_NAME is None


def test_span_normalizes_uuids_and_omits_none_attributes(capfire: CaptureLogfire) -> None:
    job_id = uuid.uuid4()
    error_file_id = uuid.uuid4()

    with span("translation.step", job_id=job_id, provider_batch_id=None, model="qwen-flash") as active_span:
        set_span_attributes(active_span, error_file_id=error_file_id, partial_output_file_id=None)

    spans = capfire.exporter.exported_spans_as_dict()
    assert len(spans) == 1
    attrs = spans[0]["attributes"]
    assert spans[0]["name"] == "translation.step"
    assert attrs["job_id"] == str(job_id)
    assert attrs["model"] == "qwen-flash"
    assert attrs["error_file_id"] == str(error_file_id)
    assert "provider_batch_id" not in attrs
    assert "partial_output_file_id" not in attrs


async def test_fastapi_instrumentation_excludes_healthz(capfire: CaptureLogfire) -> None:
    app = create_app()

    @app.get("/_test-ok")
    async def ok() -> dict[str, str]:
        return {"status": "ok"}

    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://testserver") as client:
        health_resp = await client.get("/healthz")
        ok_resp = await client.get("/_test-ok")

    assert health_resp.status_code == 200
    assert ok_resp.status_code == 200
    request_spans = [
        item
        for item in capfire.exporter.exported_spans_as_dict()
        if item["attributes"].get("logfire.span_type") != "log"
    ]
    assert [item["name"] for item in request_spans] == ["GET /_test-ok"]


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
