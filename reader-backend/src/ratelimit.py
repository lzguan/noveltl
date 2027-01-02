import math
import time
from collections import deque
from collections.abc import Callable

from fastapi import Request


def extract_client_ip(request: Request) -> str:
    forwarded_for = request.headers.get("x-forwarded-for", "")
    if forwarded_for:
        return forwarded_for.split(",", 1)[0].strip()
    if request.client is not None:
        return request.client.host
    return ""


class SlidingWindowRateLimiter:
    def __init__(
        self,
        *,
        window_seconds: float = 60.0,
        max_keys: int = 10_000,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._window_seconds = window_seconds
        self._max_keys = max_keys
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}

    def check_and_record(self, key: str, limit: int) -> int | None:
        if limit <= 0:
            return None

        now = self._clock()
        cutoff = now - self._window_seconds
        bucket = self._hits.get(key)
        if bucket is not None:
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if not bucket:
                del self._hits[key]
                bucket = None

        if bucket is not None and len(bucket) >= limit:
            retry_after = math.ceil(bucket[0] + self._window_seconds - now)
            return max(1, retry_after)

        if bucket is None:
            if len(self._hits) >= self._max_keys:
                self._prune_expired(cutoff)
                if len(self._hits) >= self._max_keys:
                    oldest_key = next(iter(self._hits))
                    del self._hits[oldest_key]
            bucket = deque()
            self._hits[key] = bucket

        bucket.append(now)
        return None

    def _prune_expired(self, cutoff: float) -> None:
        expired_keys = [key for key, bucket in self._hits.items() if not bucket or bucket[-1] <= cutoff]
        for key in expired_keys:
            del self._hits[key]

    def reset(self) -> None:
        self._hits.clear()


feedback_rate_limiter = SlidingWindowRateLimiter()
login_rate_limiter = SlidingWindowRateLimiter()


def get_feedback_rate_limiter() -> SlidingWindowRateLimiter:
    return feedback_rate_limiter


def get_login_rate_limiter() -> SlidingWindowRateLimiter:
    return login_rate_limiter
