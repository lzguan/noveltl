from typing import Literal

from pydantic import Field, SecretStr, field_validator

from src.config import BaseConfig


class FileStoreSettings(BaseConfig):
    FILE_STORE_NAME: str = Field(default="default", min_length=1, max_length=32)
    S3_ENDPOINT_URL: str | None = None
    S3_BUCKET: str = Field(default="noveltl", min_length=1, max_length=255)
    S3_REGION: str = Field(default="garage", min_length=1)
    S3_ADDRESSING_STYLE: Literal["auto", "path", "virtual"] = "path"
    AWS_ACCESS_KEY_ID: str | None = Field(default=None, min_length=1)
    AWS_SECRET_ACCESS_KEY: SecretStr | None = None

    @field_validator("S3_ENDPOINT_URL", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", mode="before")
    @classmethod
    def empty_str_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value


file_store_settings = FileStoreSettings()
