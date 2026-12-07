from pydantic import Field

from src.config import BaseConfig


class InceptionSettings(BaseConfig):
    INCEPTION_API_KEY: str = Field(default="")
    INCEPTION_API_URL: str = Field(default="https://api.inceptionlabs.ai/v1")


inception_settings = InceptionSettings()
