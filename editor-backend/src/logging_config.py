from __future__ import annotations

import logging
import os
import sys
import uuid
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Literal, LiteralString

import logfire

from src.config import log_settings

if TYPE_CHECKING:
    from fastapi import FastAPI

LOG_FORMAT = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
_QUIET_LOGGERS = ("httpcore", "urllib3", "botocore", "aiobotocore")


def _normalize_attributes(attributes: Mapping[str, Any]) -> dict[str, Any]:
    return {
        key: str(value) if isinstance(value, uuid.UUID) else value
        for key, value in attributes.items()
        if value is not None
    }


def configure_logging(level_name: str | None = None, *, service_name: str | None = None) -> None:
    resolved_name = (level_name or log_settings.LOG_LEVEL).upper()
    level = getattr(logging, resolved_name, logging.INFO)

    token = log_settings.LOGFIRE_TOKEN.get_secret_value() if log_settings.LOGFIRE_TOKEN is not None else None
    resolved_service_name = log_settings.LOGFIRE_SERVICE_NAME or service_name
    environment = log_settings.LOGFIRE_ENVIRONMENT
    send_to_logfire: Literal[False, "if-token-present"] = (
        False if "PYTEST_VERSION" in os.environ else "if-token-present"
    )

    logfire.configure(
        token=token,
        send_to_logfire=send_to_logfire,
        service_name=resolved_service_name,
        environment=environment,
        console=False,
        distributed_tracing=False,
        inspect_arguments=False,
    )

    root = logging.getLogger()
    root.setLevel(level)

    if not any(type(handler) is logging.StreamHandler for handler in root.handlers):
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(logging.Formatter(LOG_FORMAT))
        root.addHandler(handler)

    if not any(isinstance(handler, logfire.LogfireLoggingHandler) for handler in root.handlers):
        root.addHandler(logfire.LogfireLoggingHandler())

    for name in _QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)


def instrument_fastapi(app: FastAPI) -> None:
    logfire.instrument_fastapi(app, excluded_urls=["/healthz"])


def span(name: LiteralString, **attributes: Any) -> logfire.LogfireSpan:
    return logfire.span(name, **_normalize_attributes(attributes))


def set_span_attributes(active_span: logfire.LogfireSpan, **attributes: Any) -> None:
    normalized = _normalize_attributes(attributes)
    if normalized:
        active_span.set_attributes(normalized)
