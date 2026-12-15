import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, status

from src.auth.dependencies import get_current_user
from src.auth.models import User
from src.requests.cache import CacheEntry, TTLCache
from src.requests.dependencies import get_redis_cache
from src.schemas import DetailHTTPErrorResponse

router = APIRouter()


@router.get(
    "/cached/{cachedId}",
    responses={
        404: {"model": DetailHTTPErrorResponse, "description": "Cached result not found."},
    },
)
async def get_cached_result(
    cached_id: Annotated[uuid.UUID, Path(alias="cachedId")],
    current_user: Annotated[User, Depends(get_current_user)],
    cache: Annotated[TTLCache, Depends(get_redis_cache)],
) -> CacheEntry:
    cached_result = await cache.aget(current_user.user_id, cached_id)
    if cached_result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cached result not found.")
    return cached_result
