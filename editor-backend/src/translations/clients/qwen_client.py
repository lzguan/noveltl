import asyncio
import logging
import random
from collections.abc import AsyncIterable, AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from tempfile import TemporaryFile

from openai import APIConnectionError, APIStatusError, AsyncOpenAI, NotFoundError
from pydantic import NonNegativeFloat, NonNegativeInt, PositiveInt, validate_call

from src.translations.clients.batch_jobs import (
    BatchJobClient,
    BatchJobComplete,
    BatchJobFailed,
    BatchJobId,
    BatchJobPending,
    BatchJobPoll,
    BatchOutputId,
    BatchOutputNotFoundError,
)

logger = logging.getLogger(__name__)

DEFAULT_RETRY_BASE_DELAY_SECONDS = 1.0
DEFAULT_RETRY_MAX_DELAY_SECONDS = 30.0
_RETRYABLE_STATUS_CODES = frozenset({408, 409, 429})


def _is_retryable_submit_error(exc: Exception) -> bool:
    if isinstance(exc, APIConnectionError):
        return True
    if isinstance(exc, APIStatusError):
        return exc.status_code in _RETRYABLE_STATUS_CODES or exc.status_code >= 500
    return False


def _retry_after_seconds(exc: Exception) -> float | None:
    if not isinstance(exc, APIStatusError):
        return None
    headers = exc.response.headers
    retry_after_ms = headers.get("retry-after-ms")
    if retry_after_ms is not None:
        try:
            return max(float(retry_after_ms) / 1000.0, 0.0)
        except ValueError:
            pass
    retry_after = headers.get("retry-after")
    if retry_after is None:
        return None
    try:
        return max(float(retry_after), 0.0)
    except ValueError:
        pass
    try:
        retry_at = parsedate_to_datetime(retry_after)
    except TypeError, ValueError:
        return None
    if retry_at.tzinfo is None:
        retry_at = retry_at.replace(tzinfo=UTC)
    return max((retry_at - datetime.now(UTC)).total_seconds(), 0.0)


class QwenClient(BatchJobClient):
    """A client for Qwen batch jobs."""

    @validate_call
    def __init__(
        self,
        api_key: str,
        base_url: str,
        *,
        max_concurrency: PositiveInt,
        max_retries: NonNegativeInt,
        retry_base_delay: NonNegativeFloat = DEFAULT_RETRY_BASE_DELAY_SECONDS,
        retry_max_delay: NonNegativeFloat = DEFAULT_RETRY_MAX_DELAY_SECONDS,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url
        self.max_concurrency = max_concurrency
        self.max_retries = max_retries
        self.retry_base_delay = retry_base_delay
        self.retry_max_delay = retry_max_delay
        self._submit_semaphore = asyncio.Semaphore(max_concurrency)

    def _client(self) -> AsyncOpenAI:
        return AsyncOpenAI(api_key=self.api_key, base_url=self.base_url)

    def _retry_delay_seconds(self, attempt: int, exc: Exception) -> float:
        header_delay = _retry_after_seconds(exc)
        if header_delay is not None:
            return min(header_delay, self.retry_max_delay)
        if self.retry_base_delay <= 0 or self.retry_max_delay <= 0:
            return 0.0
        exp_delay = min(self.retry_base_delay * (2 ** (attempt - 1)), self.retry_max_delay)
        return exp_delay * random.uniform(0.75, 1.0)

    async def _retry_submit[T](self, operation: str, fn: Callable[[], Awaitable[T]]) -> T:
        attempt = 0
        while True:
            try:
                return await fn()
            except Exception as exc:
                if attempt >= self.max_retries or not _is_retryable_submit_error(exc):
                    raise
                attempt += 1
                delay = self._retry_delay_seconds(attempt, exc)
                logger.warning(
                    "Retrying Qwen %s after transient error (attempt=%d/%d delay=%.2fs): %s",
                    operation,
                    attempt,
                    self.max_retries,
                    delay,
                    exc,
                )
                if delay > 0:
                    await asyncio.sleep(delay)

    async def poll_batch_job(self, job_id: BatchJobId) -> BatchJobPoll:
        async with self._client() as client:
            response = await client.batches.retrieve(job_id)
        if (
            response.status == "pending"
            or response.status == "in_progress"
            or response.status == "finalizing"
            or response.status == "validating"
        ):
            return BatchJobPending()
        elif response.status == "completed":
            if not response.output_file_id:
                return BatchJobFailed(
                    error=f"Batch job {job_id} completed without an output file ID (error_file_id={response.error_file_id})"
                )

            return BatchJobComplete(output_id=BatchOutputId(response.output_file_id))
        else:
            return BatchJobFailed(error=f"Batch job {job_id} failed with status {response.status}: response={response}")

    async def create_batch_job(self, content: AsyncIterable[bytes]) -> BatchJobId:
        # The SDK uploads a file object, not an async stream, so spool the input first.
        with TemporaryFile(mode="w+b") as spool:
            async for chunk in content:
                spool.write(chunk)
            async with self._submit_semaphore, self._client() as client:
                no_retry_client = client.with_options(max_retries=0)

                async def upload_file() -> str:
                    spool.seek(0)
                    file_obj = await no_retry_client.files.create(file=("input.jsonl", spool), purpose="batch")
                    return file_obj.id

                file_id = await self._retry_submit("files.create", upload_file)

                async def create_batch() -> BatchJobId:
                    response = await no_retry_client.batches.create(
                        input_file_id=file_id, endpoint="/v1/chat/completions", completion_window="24h"
                    )
                    return BatchJobId(response.id)

                return await self._retry_submit("batches.create", create_batch)

    async def fetch_batch_output(self, output_id: BatchOutputId) -> AsyncIterator[bytes]:
        try:
            async with self._client() as client:
                async with client.files.with_streaming_response.content(file_id=output_id) as response:
                    async for chunk in response.iter_bytes():
                        yield chunk
        except NotFoundError as exc:
            raise BatchOutputNotFoundError(f"Provider output {output_id} not found: {exc}") from exc

    async def fetch_batch_errors(self, job_id: BatchJobId) -> AsyncIterator[bytes]:
        async with self._client() as client:
            batch = await client.batches.retrieve(job_id)
            if not batch.error_file_id:
                return
            async with client.files.with_streaming_response.content(file_id=batch.error_file_id) as response:
                async for chunk in response.iter_bytes():
                    yield chunk
