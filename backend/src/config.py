from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class BaseConfig(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", ".env.studio"), extra="ignore")


class StudioConfig(BaseConfig):
    model_config = SettingsConfigDict(
        env_file=(".env", ".env.studio"),
        env_prefix="STUDIO_",
        extra="ignore",
    )


class DatabaseSettings(StudioConfig):
    DB_URL: str = Field(default="", min_length=1)


class RedisSettings(StudioConfig):
    REDIS_HOST: str = Field(default="", min_length=1)
    REDIS_PORT: int = Field(default=6379, gt=0)

    FILTERS_DATABASE: int = Field(default=0, ge=0)
    REQUESTS_DATABASE: int = Field(default=2, ge=0)
    AGENT_DATABASE: int = Field(default=3, ge=0)
    TRANSLATIONS_DATABASE: int = Field(default=4, ge=0)
    JOBS_DATABASE: int = Field(default=5, ge=0)


class AppSettings(StudioConfig):
    ENABLE_DOCS: bool = Field(default=False)


class LogSettings(BaseConfig):
    LOG_LEVEL: Literal["INFO", "WARNING", "ERROR", "DEBUG"] = Field(default="INFO", min_length=1)


database_settings = DatabaseSettings()
redis_settings = RedisSettings()
app_settings = AppSettings()
log_settings = LogSettings()
