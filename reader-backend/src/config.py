from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class ReaderSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", ".env.reader"), extra="ignore")

    READER_DB_URL: str = Field(
        default="postgresql+psycopg://reader:reader@reader-db:5432/reader",
        min_length=1,
    )
    READER_PUBLIC_BASE_URL: str = Field(default="http://localhost:5174", min_length=1)
    READER_INSTANCE_NAME: str = Field(default="NovelTL Reader", min_length=1)
    READER_ADMIN_SECRET: str = Field(default="")
    READER_ADMIN_TOKEN_TTL_SECONDS: int = Field(default=86400, ge=60)
    READER_FEEDBACK_HASH_SALT: str = Field(default="")
    READER_FEEDBACK_RATE_LIMIT_PER_MINUTE: int = Field(default=30, ge=0)
    READER_LOGIN_RATE_LIMIT_PER_MINUTE: int = Field(default=10, ge=0)
    READER_ENABLE_DOCS: bool = Field(default=False)

    @property
    def normalized_public_base_url(self) -> str:
        return self.READER_PUBLIC_BASE_URL.rstrip("/")

    @property
    def is_admin_configured(self) -> bool:
        return bool(self.READER_ADMIN_SECRET.strip())

    @property
    def feedback_hash_salt(self) -> str:
        if self.READER_FEEDBACK_HASH_SALT.strip():
            return self.READER_FEEDBACK_HASH_SALT.strip()
        if self.READER_ADMIN_SECRET.strip():
            return self.READER_ADMIN_SECRET.strip()
        return "noveltl-reader-dev-feedback-salt"


reader_settings = ReaderSettings()


def novel_public_url(novel_id: object) -> str:
    return f"{reader_settings.normalized_public_base_url}/novel/{novel_id}"
