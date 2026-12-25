import asyncio
import json
from collections.abc import AsyncIterator

import httpx2
import pytest
from openai import AsyncOpenAI, BadRequestError, InternalServerError, RateLimitError

from src.translations.clients.batch_jobs import (
    BatchJobComplete,
    BatchJobFailed,
    BatchJobId,
    BatchOutputId,
    BatchOutputNotFoundError,
)
from src.translations.clients.qwen_client import QwenClient


class UploadChunks:
    def __init__(self) -> None:
        self.closed = False

    async def stream(self) -> AsyncIterator[bytes]:
        try:
            yield b'{"custom_id":'
            yield b'"chapter-1"}\n'
        finally:
            self.closed = True


def _qwen_client(
    *,
    max_concurrency: int = 4,
    max_retries: int = 0,
    retry_base_delay: float = 0.0,
    retry_max_delay: float = 30.0,
) -> QwenClient:
    return QwenClient(
        api_key="test-key",
        base_url="https://example.invalid",
        max_concurrency=max_concurrency,
        max_retries=max_retries,
        retry_base_delay=retry_base_delay,
        retry_max_delay=retry_max_delay,
    )


@pytest.mark.parametrize("upload_status", [200, 500])
async def test_upload_stream_is_not_replayed_and_is_closed(upload_status: int, monkeypatch: pytest.MonkeyPatch) -> None:
    # Submission workers rely on upload failures propagating without an SDK
    # replay. Keep SDK/multipart behavior real and replace only HTTP transport,
    # avoiding paid calls and forcing a retryable failure.
    requests: list[httpx2.Request] = []
    chunks = UploadChunks()

    def handle(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        if request.url.path == "/files":
            assert chunks.closed
            assert b'filename="input.jsonl"' in request.content
            assert b'{"custom_id":"chapter-1"}\n' in request.content
            if upload_status == 500:
                return httpx2.Response(500, json={"error": {"message": "temporary failure"}})
            return httpx2.Response(
                200,
                json={
                    "id": "file-1",
                    "bytes": 26,
                    "created_at": 1,
                    "filename": "input.jsonl",
                    "object": "file",
                    "purpose": "batch",
                },
            )
        assert request.url.path == "/batches"
        assert json.loads(request.content)["input_file_id"] == "file-1"
        return httpx2.Response(200, json={"id": "batch-1", "object": "batch", "status": "validating"})

    client = _qwen_client(max_retries=0)
    sdk = AsyncOpenAI(
        api_key="test-key",
        base_url="https://example.invalid",
        max_retries=2,
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handle)),
    )
    monkeypatch.setattr(client, "_client", lambda: sdk)
    if upload_status == 500:
        with pytest.raises(InternalServerError):
            await client.create_batch_job(chunks.stream())
        assert [request.url.path for request in requests] == ["/files"]
    else:
        assert await client.create_batch_job(chunks.stream()) == "batch-1"
        assert [request.url.path for request in requests] == ["/files", "/batches"]
    assert sdk.max_retries == 2
    assert chunks.closed


async def test_submit_retries_transient_upload_and_batch_errors_with_rewound_spool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    file_attempts = 0
    batch_attempts = 0
    chunks = UploadChunks()

    def handle(request: httpx2.Request) -> httpx2.Response:
        nonlocal file_attempts, batch_attempts
        if request.url.path == "/files":
            file_attempts += 1
            assert b'filename="input.jsonl"' in request.content
            assert b'{"custom_id":"chapter-1"}\n' in request.content
            if file_attempts == 1:
                return httpx2.Response(
                    429, headers={"retry-after-ms": "0"}, json={"error": {"message": "rate limited"}}
                )
            if file_attempts == 2:
                raise httpx2.ConnectError("transient disconnect", request=request)
            return httpx2.Response(
                200,
                json={
                    "id": "file-1",
                    "bytes": 26,
                    "created_at": 1,
                    "filename": "input.jsonl",
                    "object": "file",
                    "purpose": "batch",
                },
            )
        assert request.url.path == "/batches"
        assert json.loads(request.content)["input_file_id"] == "file-1"
        batch_attempts += 1
        if batch_attempts == 1:
            return httpx2.Response(503, json={"error": {"message": "overloaded"}})
        return httpx2.Response(200, json={"id": "batch-1", "object": "batch", "status": "validating"})

    client = _qwen_client(max_retries=2, retry_base_delay=0.0)
    monkeypatch.setattr(
        client,
        "_client",
        lambda: AsyncOpenAI(
            api_key="test-key",
            base_url="https://example.invalid",
            max_retries=2,
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handle)),
        ),
    )

    assert await client.create_batch_job(chunks.stream()) == "batch-1"
    assert file_attempts == 3
    assert batch_attempts == 2
    assert chunks.closed


async def test_submit_does_not_retry_permanent_4xx_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        calls.append(request.url.path)
        if request.url.path == "/files":
            return httpx2.Response(400, json={"error": {"message": "bad file"}})
        raise AssertionError(f"Unexpected request: {request.url.path}")

    client = _qwen_client(max_retries=3, retry_base_delay=0.0)
    monkeypatch.setattr(
        client,
        "_client",
        lambda: AsyncOpenAI(
            api_key="test-key",
            base_url="https://example.invalid",
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handle)),
        ),
    )

    with pytest.raises(BadRequestError):
        await client.create_batch_job(UploadChunks().stream())
    assert calls == ["/files"]


async def test_submit_respects_retry_after_capped_by_retry_max_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    attempts = 0
    sleeps: list[float] = []

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    def handle(request: httpx2.Request) -> httpx2.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx2.Response(429, headers={"retry-after-ms": "250"}, json={"error": {"message": "slow down"}})
        if attempts == 2:
            return httpx2.Response(429, headers={"retry-after": "120"}, json={"error": {"message": "slow down"}})
        return httpx2.Response(429, json={"error": {"message": "still limited"}})

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    client = _qwen_client(max_retries=2, retry_base_delay=1.0, retry_max_delay=15.0)
    monkeypatch.setattr(
        client,
        "_client",
        lambda: AsyncOpenAI(
            api_key="test-key",
            base_url="https://example.invalid",
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handle)),
        ),
    )

    with pytest.raises(RateLimitError):
        await client.create_batch_job(UploadChunks().stream())
    assert attempts == 3
    assert sleeps == [0.25, 15.0]


async def test_submit_bounds_concurrent_submissions_with_semaphore(monkeypatch: pytest.MonkeyPatch) -> None:
    in_flight = 0
    peak_in_flight = 0
    started = 0
    release = asyncio.Event()

    async def handle(request: httpx2.Request) -> httpx2.Response:
        nonlocal in_flight, peak_in_flight, started
        if request.url.path == "/files":
            in_flight += 1
            peak_in_flight = max(peak_in_flight, in_flight)
            started += 1
            if started == 2:
                release.set()
            await release.wait()
            await asyncio.sleep(0)
            in_flight -= 1
            return httpx2.Response(
                200,
                json={
                    "id": f"file-{started}",
                    "bytes": 26,
                    "created_at": 1,
                    "filename": "input.jsonl",
                    "object": "file",
                    "purpose": "batch",
                },
            )
        assert request.url.path == "/batches"
        file_id = json.loads(request.content)["input_file_id"]
        return httpx2.Response(200, json={"id": f"batch-{file_id}", "object": "batch", "status": "validating"})

    client = _qwen_client(max_concurrency=2, max_retries=0)
    monkeypatch.setattr(
        client,
        "_client",
        lambda: AsyncOpenAI(
            api_key="test-key",
            base_url="https://example.invalid",
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handle)),
        ),
    )

    results = await asyncio.gather(*(client.create_batch_job(UploadChunks().stream()) for _ in range(4)))
    assert len(results) == 4
    assert peak_in_flight == 2


async def test_poll_completed_without_output_file_returns_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    def handle(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200,
            json={
                "id": "batch-failed",
                "object": "batch",
                "status": "completed",
                "completion_window": "24h",
                "created_at": 1,
                "endpoint": "/v1/chat/completions",
                "input_file_id": "file-in",
                "output_file_id": None,
                "error_file_id": "file-err",
            },
        )

    client = _qwen_client()
    monkeypatch.setattr(
        client,
        "_client",
        lambda: AsyncOpenAI(
            api_key="test-key",
            base_url="https://example.invalid",
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handle)),
        ),
    )

    polled = await client.poll_batch_job(BatchJobId("batch-failed"))
    assert isinstance(polled, BatchJobFailed)
    assert "file-err" in polled.error


@pytest.mark.parametrize(
    ("error_file_id", "expected"),
    [
        (None, b""),
        ("file-err", b'{"custom_id":"err"}\n'),
    ],
)
async def test_fetch_batch_errors_streams_error_file_when_present(
    error_file_id: str | None,
    expected: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handle(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/batches/batch-1":
            return httpx2.Response(
                200,
                json={
                    "id": "batch-1",
                    "object": "batch",
                    "status": "completed",
                    "completion_window": "24h",
                    "created_at": 1,
                    "endpoint": "/v1/chat/completions",
                    "input_file_id": "file-in",
                    "output_file_id": "file-out",
                    "error_file_id": error_file_id,
                },
            )
        if request.url.path == "/files/file-err/content":
            return httpx2.Response(200, content=b'{"custom_id":"err"}\n')
        raise AssertionError(f"Unexpected request: {request.url.path}")

    client = _qwen_client()
    monkeypatch.setattr(
        client,
        "_client",
        lambda: AsyncOpenAI(
            api_key="test-key",
            base_url="https://example.invalid",
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handle)),
        ),
    )

    polled = await client.poll_batch_job(BatchJobId("batch-1"))
    assert polled == BatchJobComplete(output_id=BatchOutputId("file-out"))
    payload = b"".join([chunk async for chunk in client.fetch_batch_errors(BatchJobId("batch-1"))])
    assert payload == expected


async def test_fetch_batch_output_404_raises_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    def handle(request: httpx2.Request) -> httpx2.Response:
        assert request.url.path == "/files/file-expired/content"
        return httpx2.Response(404, json={"error": {"message": "file expired"}})

    client = _qwen_client()
    monkeypatch.setattr(
        client,
        "_client",
        lambda: AsyncOpenAI(
            api_key="test-key",
            base_url="https://example.invalid",
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handle)),
        ),
    )

    with pytest.raises(BatchOutputNotFoundError):
        _ = [chunk async for chunk in client.fetch_batch_output(BatchOutputId("file-expired"))]
