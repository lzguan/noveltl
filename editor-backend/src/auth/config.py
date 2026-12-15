from pydantic import Field

from src.config import EditorConfig


class AuthSettings(EditorConfig):
    SECRET_KEY: str = Field(default="", min_length=1)
    COOKIE_SECURE: bool = True


auth_settings = AuthSettings()
SECRET_KEY: str = auth_settings.SECRET_KEY
AUTH_COOKIE_NAME = "editor_access_token"
ACCESS_TOKEN_EXPIRE_MINUTES = 1440
ALGORITHM = "HS256"
