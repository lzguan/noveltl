import asyncio
import os
import time
import uuid

import pytest
import redis.asyncio

import src.requests.cache as cache_module
from src.requests.cache import CacheEntry, RedisCache, make_cache_key

REDIS_TEST_DATABASE = 13


@pytest.mark.asyncio
async def test_redis_cache_preserves_entries_conflicts_and_expiration(monkeypatch: pytest.MonkeyPatch) -> None:
    host = os.getenv("EDITOR_TEST_REDIS_HOST", "editor-test-redis")
    port = int(os.getenv("EDITOR_TEST_REDIS_PORT", "6379"))
    async_client = redis.asyncio.Redis(host=host, port=port, db=REDIS_TEST_DATABASE, decode_responses=True)
    await async_client.flushdb()
    monkeypatch.setattr(cache_module, "get_redis_for_ttl_cache_async", lambda: async_client)
    cache = RedisCache()

    initial: CacheEntry = {
        "status": "pending",
        "status_code": None,
        "response": None,
        "error": None,
    }
    success: CacheEntry = {
        "status": "success",
        "status_code": 200,
        "response": {"chapterContentId": str(uuid.uuid4()), "version": 2},
        "error": None,
    }

    try:
        user_id = uuid.uuid4()
        other_user_id = uuid.uuid4()
        async_key = uuid.uuid4()
        assert await cache.ainsert(user_id, async_key, initial, expire=30) is True
        assert await cache.ainsert(user_id, async_key, success, expire=30) is False
        assert await cache.aget(user_id, async_key) == initial
        assert await cache.aget(other_user_id, async_key) is None
        assert await cache.ainsert(other_user_id, async_key, success, expire=30) is True

        await cache.aset(user_id, async_key, success, expire=1)
        assert await cache.aget(user_id, async_key) == success
        assert await async_client.ttl(make_cache_key(user_id, async_key)) in {0, 1}

        deadline = time.monotonic() + 2
        while await cache.aget(user_id, async_key) is not None and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        assert await cache.aget(user_id, async_key) is None
    finally:
        await async_client.flushdb()
        await async_client.aclose()
