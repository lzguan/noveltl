import json
from collections.abc import AsyncIterator

import httpx2
import pytest
from openai import AsyncOpenAI, InternalServerError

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

    client = QwenClient(api_key="test-key", base_url="https://example.invalid")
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

    client = QwenClient(api_key="test-key", base_url="https://example.invalid")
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

    client = QwenClient(api_key="test-key", base_url="https://example.invalid")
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

    client = QwenClient(api_key="test-key", base_url="https://example.invalid")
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
