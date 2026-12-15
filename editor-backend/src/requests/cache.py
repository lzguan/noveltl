"""
Cache decorators for request results. Record results/status of requests in a TTL cache to allow clients to poll for results of long-running requests without needing to re-run the request.
"""

import json
import uuid
from typing import Literal, Protocol, TypedDict

from src.requests.redis_conn import get_redis_for_ttl_cache_async

RequestStatus = Literal["pending", "success", "failure"]


class CacheError(TypedDict):
    detail: str
    cacheConflict: bool


class CacheEntry(TypedDict):
    status: RequestStatus
    status_code: int | None
    response: dict | None
    error: CacheError | None


def make_cache_key(user_id: uuid.UUID, key: uuid.UUID) -> str:
    return f"{user_id}:{key}"


class TTLCache(Protocol):
    async def aget(self, user_id: uuid.UUID, key: uuid.UUID) -> CacheEntry | None: ...
    async def aset(self, user_id: uuid.UUID, key: uuid.UUID, value: CacheEntry, expire: int) -> None: ...
    async def ainsert(self, user_id: uuid.UUID, key: uuid.UUID, value: CacheEntry, expire: int) -> bool: ...


class RedisCache(TTLCache):
    def __init__(self):
        pass

    async def aget(self, user_id: uuid.UUID, key: uuid.UUID) -> CacheEntry | None:
        value = await get_redis_for_ttl_cache_async().get(make_cache_key(user_id, key))
        if value is not None:
            return json.loads(value)
        return None

    async def aset(self, user_id: uuid.UUID, key: uuid.UUID, value: CacheEntry, expire: int) -> None:
        await get_redis_for_ttl_cache_async().set(make_cache_key(user_id, key), json.dumps(value), ex=expire)

    async def ainsert(self, user_id: uuid.UUID, key: uuid.UUID, value: CacheEntry, expire: int) -> bool:
        return (
            True
            if await get_redis_for_ttl_cache_async().set(
                make_cache_key(user_id, key), json.dumps(value), ex=expire, nx=True
            )
            else False
        )


redis_cache = RedisCache()
