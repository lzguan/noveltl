"""This module provides global config variables."""

import logging
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

uvicorn_logger = logging.getLogger("uvicorn.info")


class BaseConfig(BaseSettings):
    """Base config class."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


class DatabaseSettings(BaseConfig):
    """Settings class for global config variables."""

    DB_HOST: str = Field(default="", min_length=1)
    DB_USER: str = Field(default="", min_length=1)
    DB_PASSWORD: str = Field(default="", min_length=1)
    DB_NAME: str = Field(default="", min_length=1)
    DB_URL: str = Field(default="", min_length=1)


class AuthSettings(BaseConfig):
    """Settings class for authentication config variables."""

    SECRET_KEY: str = Field(default="", min_length=1)


class RedisSettings(BaseConfig):
    """Settings class for redis config variables."""

    REDIS_HOST: str = Field(default="", min_length=1)
    REDIS_PORT: int = Field(default=6379, gt=0)

    FILTERS_DATABASE: int = Field(default=0, ge=0)
    AUTOLABELS_DATABASE: int = Field(default=1, ge=0)
    REQUESTS_DATABASE: int = Field(default=2, ge=0)
    AGENT_DATABASE: int = Field(default=3, ge=0)
    TRANSLATIONS_DATABASE: int = Field(default=4, ge=0)
    JOBS_DATABASE: int = Field(default=5, ge=0)


class LogSettings(BaseConfig):
    """Settings class for logging config variables."""

    LOG_LEVEL: Literal["INFO", "WARNING", "ERROR", "DEBUG"] = Field(default="INFO", min_length=1)
    LOG_OUTPUT: Literal["FILE", "STREAM", "BOTH"] = Field(default="BOTH", min_length=1)
    BACKEND_LOG_DIR: Path = Path("logs")
    MEMORY_AGENT_LOG_DIR: Path = Path("logs")
    MEMORY_AGENT_LOG_FILENAME: str = Field(default="memory-agent-local.jsonl", min_length=1, max_length=255)

    @field_validator("MEMORY_AGENT_LOG_FILENAME")
    @classmethod
    def validate_memory_agent_log_filename(cls, filename: str) -> str:
        if filename in {".", ".."} or "/" in filename or "\\" in filename:
            raise ValueError("MEMORY_AGENT_LOG_FILENAME must be a filename, not a path")
        if not filename.endswith(".jsonl"):
            raise ValueError("MEMORY_AGENT_LOG_FILENAME must end with .jsonl")
        return filename


class QwenSettings(BaseConfig):
    """Settings for the Qwen model."""

    QWEN_API_KEY: str = Field(default="")
    QWEN_API_URL: str = Field(default="")


class OpenRouterSettings(BaseConfig):
    """Settings for OpenRouter batch translation."""

    OPENROUTER_API_KEY: str = Field(default="")
    OPENROUTER_API_URL: str = Field(default="https://openrouter.ai/api/v1")


class DeepseekSettings(BaseConfig):
    """Settings for the Deepseek model."""

    DEEPSEEK_API_KEY: str = Field(default="")
    DEEPSEEK_API_URL: str = Field(default="https://api.deepseek.com")


class InceptionSettings(BaseConfig):
    """Settings for the Mercury model."""

    INCEPTION_API_KEY: str = Field(default="")
    INCEPTION_API_URL: str = Field(default="https://api.inceptionlabs.ai/v1")


class PublishingSettings(BaseConfig):
    ALLOW_PRIVATE_PUBLISH_TARGETS: bool = Field(default=False)
    PUBLISH_KEY_ENCRYPTION_SECRET: str = Field(default="")
    PUBLISH_CHUNK_SIZE: int = Field(default=50, ge=1, le=200)
    PUBLISH_STALE_SECONDS: int = Field(default=300, ge=30)
    PUBLISH_HTTP_TIMEOUT_SECONDS: float = Field(default=30.0, gt=0)


class NerSettings(BaseConfig):
    NER_API_URL: str = Field(default="")
    NER_API_KEY: str = Field(default="")
    NER_MODELS_CACHE_TTL_SECONDS: float = Field(default=300.0, gt=0)
    NER_HTTP_TIMEOUT_SECONDS: float = Field(default=30.0, gt=0)
    NER_FAST_POLL_SECONDS: float = Field(default=15.0, ge=0)
    NER_SYNC_STALE_SECONDS: int = Field(default=120, ge=10)


qwen_settings = QwenSettings()
openrouter_settings = OpenRouterSettings()
deepseek_settings = DeepseekSettings()
inception_settings = InceptionSettings()
publishing_settings = PublishingSettings()
ner_settings = NerSettings()

database_settings = DatabaseSettings()
auth_settings = AuthSettings()
redis_settings = RedisSettings()
log_settings = LogSettings()
