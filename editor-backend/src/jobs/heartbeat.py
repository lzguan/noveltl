import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import timedelta
from functools import wraps
from typing import NoReturn

logger = logging.getLogger(__name__)


async def run_with_heartbeat[T](
    coro: Awaitable[T],
    *,
    renew: Callable[[], Awaitable[bool]],
    interval: timedelta,
    on_lost: Callable[[], Exception],
) -> T:
    interval_seconds = interval.total_seconds()
    if interval_seconds <= 0:
        raise ValueError("interval must be positive")

    async def _run() -> T:
        return await coro

    async def _heartbeat() -> NoReturn:
        while True:
            await asyncio.sleep(interval_seconds)
            try:
                refreshed = await renew()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning("Could not refresh lease during heartbeat", exc_info=True)
                continue
            if not refreshed:
                raise on_lost()

    work_task = asyncio.create_task(_run())
    heartbeat_task = asyncio.create_task(_heartbeat())
    try:
        done, _ = await asyncio.wait(
            (work_task, heartbeat_task),
            return_when=asyncio.FIRST_COMPLETED,
        )
        if work_task in done:
            return work_task.result()
        return heartbeat_task.result()
    finally:
        for bg_task in (heartbeat_task, work_task):
            if not bg_task.done():
                bg_task.cancel()
        await asyncio.gather(heartbeat_task, work_task, return_exceptions=True)


def with_heartbeat[**P, T](
    *,
    renew: Callable[[], Awaitable[bool]],
    interval: timedelta,
    on_lost: Callable[[], Exception],
) -> Callable[[Callable[P, Awaitable[T]]], Callable[P, Awaitable[T]]]:
    if interval <= timedelta(0):
        raise ValueError("interval must be positive")

    def decorator(fn: Callable[P, Awaitable[T]]) -> Callable[P, Awaitable[T]]:
        @wraps(fn)
        async def wrapped(*args: P.args, **kwargs: P.kwargs) -> T:
            return await run_with_heartbeat(
                fn(*args, **kwargs),
                renew=renew,
                interval=interval,
                on_lost=on_lost,
            )

        return wrapped

    return decorator
