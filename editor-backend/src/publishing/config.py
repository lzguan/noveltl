from pydantic import Field

from src.config import EditorConfig


class PublishingSettings(EditorConfig):
    ALLOW_PRIVATE_PUBLISH_TARGETS: bool = Field(default=False)
    PUBLISH_KEY_ENCRYPTION_SECRET: str = Field(default="")
    PUBLISH_CHUNK_SIZE: int = Field(default=50, ge=1, le=200)
    PUBLISH_STALE_SECONDS: int = Field(default=300, ge=30)
    PUBLISH_HTTP_TIMEOUT_SECONDS: float = Field(default=30.0, gt=0)


publishing_settings = PublishingSettings()
