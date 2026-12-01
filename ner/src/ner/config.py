from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class NerApiSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", ".env.ner"), extra="ignore")

    NER_DB_URL: str = Field(
        default="postgresql+psycopg://ner:ner@ner-db:5432/ner",
        min_length=1,
    )
    NER_TEST_DB_URL: str = Field(default="")
    NER_API_KEY: str = Field(default="")
    NER_UPLOAD_CHUNK_TIMEOUT_SECONDS: float = Field(default=30.0, gt=0)
    NER_WORKER_CLAIM_SIZE: int = Field(default=4, ge=1, le=512)
    NER_INFERENCE_BATCH_SIZE: int = Field(default=8, ge=1, le=256)
    NER_WORKER_POLL_INTERVAL_SECONDS: float = Field(default=0.5, gt=0)
    NER_TORCH_NUM_THREADS: int | None = Field(default=None, ge=1)
    NER_JOB_TTL_SECONDS: int = Field(default=86400, ge=60)
    NER_CLEANUP_INTERVAL_SECONDS: float = Field(default=300.0, gt=0)

    @field_validator("NER_TORCH_NUM_THREADS", mode="before")
    @classmethod
    def empty_str_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value


ner_settings = NerApiSettings()
