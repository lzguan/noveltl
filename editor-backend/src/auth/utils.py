import hashlib
import secrets
from datetime import UTC, datetime, timedelta

import jwt
from fastapi import Response
from pwdlib import PasswordHash

from src.auth.config import ACCESS_TOKEN_EXPIRE_MINUTES, ALGORITHM, AUTH_COOKIE_NAME, SECRET_KEY, auth_settings
from src.auth.constants import INVITE_CODE_PREFIX_LEN
from src.auth.models import User

password_hash = PasswordHash.recommended()
DUMMY_PASSWORD_HASH = password_hash.hash("noveltl-dummy-password-for-timing")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return password_hash.verify(plain_password, hashed_password)


def hash_password(password: str) -> str:
    return password_hash.hash(password)


DEFAULT_ACCESS_TOKEN_TTL = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)


def create_user_access_token(user: User, expires_delta: timedelta = DEFAULT_ACCESS_TOKEN_TTL) -> str:
    expire = datetime.now(UTC) + expires_delta
    return jwt.encode(
        {"sub": str(user.user_id), "ver": user.token_version, "exp": expire},
        SECRET_KEY,
        algorithm=ALGORITHM,
    )


def hash_invite_code(raw_code: str) -> str:
    return hashlib.sha256(raw_code.strip().encode("utf-8")).hexdigest()


def generate_invite_code() -> tuple[str, str, str]:
    raw_code = secrets.token_urlsafe(18)
    code_prefix = raw_code[:INVITE_CODE_PREFIX_LEN]
    code_hash = hash_invite_code(raw_code)
    return raw_code, code_prefix, code_hash


def set_auth_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=AUTH_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=auth_settings.COOKIE_SECURE,
        path="/",
        max_age=ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )


def clear_auth_cookie(response: Response) -> None:
    response.delete_cookie(
        key=AUTH_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=auth_settings.COOKIE_SECURE,
    )
