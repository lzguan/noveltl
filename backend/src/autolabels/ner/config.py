from pydantic import Field

from src.config import BaseConfig


class NerSettings(BaseConfig):
    NER_API_URL: str = Field(default="")
    NER_API_KEY: str = Field(default="")
    NER_MODELS_CACHE_TTL_SECONDS: float = Field(default=300.0, gt=0)
    NER_HTTP_TIMEOUT_SECONDS: float = Field(default=30.0, gt=0)
    NER_FAST_POLL_SECONDS: float = Field(default=15.0, ge=0)
    NER_SYNC_STALE_SECONDS: int = Field(default=120, ge=10)


ner_settings = NerSettings()
