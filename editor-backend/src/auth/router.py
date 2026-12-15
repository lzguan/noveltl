"""
Router endpoints for auth.

Todo: Come up with a proper api.
"""

import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Response, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.ext.asyncio import AsyncSession

from src.auth.dependencies import (
    auth_cookie_scheme_optional,
    get_current_user,
    oauth2_scheme_optional,
    require_admin,
    resolve_user_from_token,
)
from src.auth.exceptions import (
    InvalidInviteCodeException,
    InviteCodeNotFoundException,
    UserAuthenticationFailedException,
    UserNameDuplicateException,
)
from src.auth.models import User as UserModel
from src.auth.schemas import (
    CreatedInviteCode,
    CreateInviteCode,
    InviteCodeSummary,
    RegisterUser,
    Token,
    User,
)
from src.auth.service import (
    authenticate_user,
    bump_user_token_version,
    create_invite_code,
    list_invite_codes,
    register_user_with_invite,
    revoke_invite_code,
)
from src.auth.utils import clear_auth_cookie, create_user_access_token, set_auth_cookie
from src.database import get_async_db
from src.exceptions import DataTooLongException
from src.schemas import DetailHTTPErrorResponse

router = APIRouter()
logger = logging.getLogger(__name__)


@router.post(
    "/token",
    response_model=Token,
    responses={
        401: {"model": DetailHTTPErrorResponse, "description": "Invalid username or password."},
    },
)
async def login_for_access_token(
    response: Response,
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
    db: Annotated[AsyncSession, Depends(get_async_db)],
):
    try:
        user = await authenticate_user(db, form_data.username, form_data.password)
    except UserAuthenticationFailedException as e:
        logger.warning("Login failed username=%s", form_data.username)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from e
    access_token = create_user_access_token(user)
    set_auth_cookie(response, access_token)
    return Token(access_token=access_token, token_type="bearer")


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
async def logout(
    response: Response,
    db: Annotated[AsyncSession, Depends(get_async_db)],
    bearer_token: Annotated[str | None, Depends(oauth2_scheme_optional)],
    cookie_token: Annotated[str | None, Depends(auth_cookie_scheme_optional)],
) -> None:
    token = bearer_token or cookie_token
    if token is not None:
        user = await resolve_user_from_token(db, token)
        if user is not None:
            await bump_user_token_version(db, user)
            logger.info("User logged out user_id=%s", user.user_id)
    clear_auth_cookie(response)


@router.post(
    "/register",
    response_model=User,
    responses={
        400: {"model": DetailHTTPErrorResponse, "description": "Invalid invite code or field too long."},
        401: {"model": DetailHTTPErrorResponse, "description": "User already logged in."},
        409: {"model": DetailHTTPErrorResponse, "description": "Username already exists."},
    },
)
async def register_user(
    request: RegisterUser,
    response: Response,
    db: Annotated[AsyncSession, Depends(get_async_db)],
    bearer_token: Annotated[str | None, Depends(oauth2_scheme_optional)],
    cookie_token: Annotated[str | None, Depends(auth_cookie_scheme_optional)],
):
    token = bearer_token or cookie_token
    if token is not None and await resolve_user_from_token(db, token) is not None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User already logged in. Log out before registering as new user.",
        )
    try:
        new_user = await register_user_with_invite(db, request)
    except InvalidInviteCodeException as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired invite code.",
        ) from e
    except UserNameDuplicateException as e:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="User with this username already exists."
        ) from e
    except DataTooLongException as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Some field too long.") from e
    access_token = create_user_access_token(new_user)
    set_auth_cookie(response, access_token)
    logger.info("User registered user_id=%s username=%s", new_user.user_id, new_user.user_name)
    return new_user


@router.post("/invite-codes", response_model=CreatedInviteCode, status_code=status.HTTP_201_CREATED)
async def mint_invite_code(
    request: CreateInviteCode,
    db: Annotated[AsyncSession, Depends(get_async_db)],
    admin_user: Annotated[UserModel, Depends(require_admin)],
):
    invite, raw_code = await create_invite_code(db, admin_user, request)
    logger.info("Invite code created invite_code_id=%s created_by=%s", invite.invite_code_id, admin_user.user_id)
    summary = InviteCodeSummary.model_validate(invite)
    return CreatedInviteCode(**summary.model_dump(), code=raw_code)


@router.get("/invite-codes", response_model=list[InviteCodeSummary])
async def get_invite_codes(
    db: Annotated[AsyncSession, Depends(get_async_db)],
    _admin_user: Annotated[UserModel, Depends(require_admin)],
):
    return await list_invite_codes(db)


@router.delete("/invite-codes/{inviteCodeId}", response_model=InviteCodeSummary)
async def delete_invite_code(
    invite_code_id: Annotated[uuid.UUID, Path(alias="inviteCodeId")],
    db: Annotated[AsyncSession, Depends(get_async_db)],
    admin_user: Annotated[UserModel, Depends(require_admin)],
):
    try:
        invite = await revoke_invite_code(db, invite_code_id)
    except InviteCodeNotFoundException as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invite code not found.") from e
    logger.info("Invite code revoked invite_code_id=%s revoked_by=%s", invite.invite_code_id, admin_user.user_id)
    return invite


@router.get("/users/me", response_model=User)
async def read_user_me(current_user: Annotated[UserModel, Depends(get_current_user)]):
    return current_user
