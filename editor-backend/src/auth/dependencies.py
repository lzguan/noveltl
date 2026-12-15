import logging
import uuid
from typing import Annotated, Any

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import APIKeyCookie, OAuth2PasswordBearer
from jwt.exceptions import InvalidTokenError
from sqlalchemy.ext.asyncio import AsyncSession

from src.auth.config import ALGORITHM, AUTH_COOKIE_NAME, SECRET_KEY
from src.auth.constants import UserType
from src.auth.exceptions import UserNotFoundException
from src.auth.models import User
from src.auth.service import query_user_by_id
from src.database import get_async_db

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="token")
oauth2_scheme_optional = OAuth2PasswordBearer(tokenUrl="token", auto_error=False)
auth_cookie_scheme_optional = APIKeyCookie(name=AUTH_COOKIE_NAME, auto_error=False)

logger = logging.getLogger(__name__)


async def resolve_user_from_token(db: AsyncSession, token: str) -> User | None:
    try:
        payload: dict[str, Any] = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except InvalidTokenError as e:
        logger.debug("Invalid token: %s", e)
        return None

    sub = payload.get("sub")
    ver = payload.get("ver")
    if not isinstance(sub, str) or not isinstance(ver, int) or isinstance(ver, bool):
        logger.debug("Token payload missing valid 'sub' or 'ver' field")
        return None

    try:
        user_id = uuid.UUID(sub)
    except ValueError:
        logger.debug("Token 'sub' is not a valid UUID")
        return None

    try:
        user = await query_user_by_id(db, user_id)
    except UserNotFoundException:
        return None

    if user.token_version != ver:
        logger.debug("Token version mismatch for user_id=%s", user.user_id)
        return None

    return user


async def get_optional_user(
    db: Annotated[AsyncSession, Depends(get_async_db)],
    bearer_token: Annotated[str | None, Depends(oauth2_scheme_optional)],
    cookie_token: Annotated[str | None, Depends(auth_cookie_scheme_optional)],
) -> User | None:
    token = bearer_token or cookie_token
    if token is None:
        return None
    user = await resolve_user_from_token(db, token)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


async def get_current_user(user: Annotated[User | None, Depends(get_optional_user)]) -> User:
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


async def require_admin(current_user: Annotated[User, Depends(get_current_user)]) -> User:
    if current_user.user_type != UserType.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin privileges required.",
        )
    return current_user
