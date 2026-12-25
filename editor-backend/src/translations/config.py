from pydantic import Field, NonNegativeInt, PositiveInt
from pydantic_settings import SettingsConfigDict

from src.config import BaseConfig


class QwenSettings(BaseConfig):
    model_config = SettingsConfigDict(env_file=(".env", ".env.editor"), extra="ignore", env_ignore_empty=True)

    QWEN_API_KEY: str = Field(default="")
    QWEN_API_URL: str = Field(default="")
    QWEN_SUBMIT_MAX_CONCURRENCY: PositiveInt = Field(default=4)
    QWEN_SUBMIT_MAX_RETRIES: NonNegativeInt = Field(default=4)
    QWEN_SYNC_MAX_CONCURRENCY: PositiveInt = Field(default=16)


class OpenRouterSettings(BaseConfig):
    OPENROUTER_API_KEY: str = Field(default="")
    OPENROUTER_API_URL: str = Field(default="https://openrouter.ai/api/v1")


qwen_settings = QwenSettings()
openrouter_settings = OpenRouterSettings()
