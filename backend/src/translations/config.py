from pydantic import Field

from src.config import BaseConfig


class QwenSettings(BaseConfig):
    QWEN_API_KEY: str = Field(default="")
    QWEN_API_URL: str = Field(default="")


class OpenRouterSettings(BaseConfig):
    OPENROUTER_API_KEY: str = Field(default="")
    OPENROUTER_API_URL: str = Field(default="https://openrouter.ai/api/v1")


qwen_settings = QwenSettings()
openrouter_settings = OpenRouterSettings()
