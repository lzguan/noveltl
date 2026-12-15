"""
Pydantic schemas for User models
"""

import uuid
from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from src.auth.constants import MAX_INVITE_CODE_NOTE_LEN, UserType
from src.schemas import Model


class User(Model):
    """
    Pydantic model for user information.

    Attributes:
        user_id: id of this user.
        user_name: Username for this user.
        user_type: A value in UserType (e.g. 'admin', or 'user')
    """

    model_config = ConfigDict(from_attributes=True, use_enum_values=True)

    user_id: uuid.UUID
    user_name: str
    user_type: UserType


class Token(BaseModel):
    """
    Pydantic schema for a JWT

    Attributes:
        access_token: Payload.
        token_type: Type of token.
    """

    access_token: str
    token_type: str


class RegisterUser(Model):
    user_name: str
    user_password: str = Field(min_length=1)
    invite_code: str = Field(min_length=1)

    @field_validator("user_name")
    @classmethod
    def validate_user_name(cls, v: str) -> str:
        trimmed = v.strip()
        if len(trimmed) < 3:
            raise ValueError("Username must be at least 3 characters long.")
        return trimmed


class CreateInviteCode(Model):
    note: str | None = Field(default=None, max_length=MAX_INVITE_CODE_NOTE_LEN)
    max_uses: int | None = Field(default=1, ge=1)
    expires_at: datetime | None = None

    @field_validator("note")
    @classmethod
    def normalize_note(cls, v: str | None) -> str | None:
        if v is None:
            return None
        trimmed = v.strip()
        return trimmed or None

    @field_validator("expires_at")
    @classmethod
    def normalize_expires_at(cls, v: datetime | None) -> datetime | None:
        if v is not None and v.tzinfo is None:
            return v.replace(tzinfo=UTC)
        return v


class InviteCodeSummary(Model):
    model_config = ConfigDict(from_attributes=True)

    invite_code_id: uuid.UUID
    code_prefix: str
    note: str | None = None
    max_uses: int | None = None
    uses_count: int
    expires_at: datetime | None = None
    revoked_at: datetime | None = None
    created_by_user_id: uuid.UUID | None = None
    created_at: datetime


class CreatedInviteCode(InviteCodeSummary):
    code: str
