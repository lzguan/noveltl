import logging
import sys

from src.config import log_settings

LOG_FORMAT = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
_QUIET_LOGGERS = ("httpcore", "urllib3", "botocore", "aiobotocore")


def configure_logging(level_name: str | None = None) -> None:
    resolved_name = (level_name or log_settings.LOG_LEVEL).upper()
    level = getattr(logging, resolved_name, logging.INFO)

    root = logging.getLogger()
    root.setLevel(level)

    if not any(type(handler) is logging.StreamHandler for handler in root.handlers):
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(logging.Formatter(LOG_FORMAT))
        root.addHandler(handler)

    for name in _QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
