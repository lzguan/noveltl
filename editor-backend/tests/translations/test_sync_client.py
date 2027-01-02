import asyncio
import json
from uuid import UUID

import httpx2
from openai import AsyncOpenAI
from pydantic import TypeAdapter

from src.lib.aiter import as_async_iter
from src.translations.clients.batch_jobs import BatchJobComplete, BatchOutputId
from src.translations.clients.sync_client import SyncChatClient
from src.translations.codecs.batch_lines import (
    BatchItem,
    BatchItemFailure,
    BatchItemSuccess,
    InferenceMessage,
    InferenceRequest,
)
from src.translations.codecs.openai_chat import OpenAIChatBatchCodec
from src.translations.types import TranslationDataKey
from test_support.aiter import alist
from tests.files.test_access import MemoryObjectStore

CODEC = OpenAIChatBatchCodec(TypeAdapter(TranslationDataKey), max_tokens_field="max_tokens")


def _line(chapter: int, text: str) -> bytes:
    return CODEC.encode_request(
        BatchItem(
            key=TranslationDataKey(UUID(int=chapter), "chapter"),
            request=InferenceRequest(
                model="qwen-flash-sync",
                messages=(InferenceMessage(role="user", content=text),),
                temperature=None,
                max_output_tokens=64,
            ),
        )
    )


def _completion(text: str) -> dict:
    return {
        "id": "completion",
        "object": "chat.completion",
        "created": 1,
        "model": "qwen-flash",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
    }


def _client(handler, store: MemoryObjectStore, *, max_retries: int = 0) -> SyncChatClient:
    def sdk() -> AsyncOpenAI:
        return AsyncOpenAI(
            api_key="test-key",
            base_url="https://example.invalid",
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)),
        )

    return SyncChatClient(
        sdk, store, provider_models={"qwen-flash-sync": "qwen-flash"}, max_concurrency=2, max_retries=max_retries
    )


async def test_batch_runs_immediately_and_reads_back_through_the_batch_codec() -> None:
    store = MemoryObjectStore()
    sent: list[dict] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        sent.append(body)
        assert request.url.path == "/chat/completions"
        prompt = body["messages"][0]["content"]
        if prompt == "reject":
            return httpx2.Response(400, json={"error": {"message": "bad request", "code": "invalid"}})
        return httpx2.Response(200, json=_completion(prompt.upper()))

    client = _client(handle, store)
    content = b"".join(_line(chapter, text) for chapter, text in ((1, "one"), (2, "reject"), (3, "three")))
    # Chunks need not align with lines.
    job_id = await client.create_batch_job(
        as_async_iter(content[offset : offset + 7] for offset in range(0, len(content), 7))
    )

    assert job_id.startswith("translations/sync-batches/") and job_id.endswith(".jsonl")
    assert await client.poll_batch_job(job_id) == BatchJobComplete(output_id=BatchOutputId(job_id))
    results = {
        result.key.chapter_id.int: result
        for line in b"".join(await alist(client.fetch_batch_output(BatchOutputId(job_id)))).splitlines()
        for result in [CODEC.decode_result(line)]
    }
    assert {body["model"] for body in sent} == {"qwen-flash"} and {body["max_tokens"] for body in sent} == {64}
    assert isinstance(results[1], BatchItemSuccess) and results[1].text == "ONE"
    assert isinstance(results[3], BatchItemSuccess) and results[3].text == "THREE"
    assert isinstance(results[2], BatchItemFailure) and results[2].code == "400"


async def test_rate_limited_requests_are_retried_by_the_sdk() -> None:
    store = MemoryObjectStore()
    calls = 0

    def handle(request: httpx2.Request) -> httpx2.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx2.Response(429, headers={"retry-after-ms": "0"}, json={"error": {"message": "slow down"}})
        return httpx2.Response(200, json=_completion("ok"))

    client = _client(handle, store, max_retries=1)
    job_id = await client.create_batch_job(as_async_iter([_line(1, "hello")]))

    (line,) = b"".join(await alist(client.fetch_batch_output(BatchOutputId(job_id)))).splitlines()
    result = CODEC.decode_result(line)
    assert calls == 2 and isinstance(result, BatchItemSuccess) and result.text == "ok"


async def test_shared_semaphore_bounds_concurrency_across_concurrent_batches() -> None:
    store = MemoryObjectStore()
    in_flight = 0
    peak_in_flight = 0
    started = 0
    reached_cap = asyncio.Event()

    async def handle(request: httpx2.Request) -> httpx2.Response:
        nonlocal in_flight, peak_in_flight, started
        in_flight += 1
        peak_in_flight = max(peak_in_flight, in_flight)
        started += 1
        if started == 2:
            reached_cap.set()
        await reached_cap.wait()
        await asyncio.sleep(0)
        in_flight -= 1
        body = json.loads(request.content)
        return httpx2.Response(200, json=_completion(body["messages"][0]["content"].upper()))

    client = _client(handle, store, max_retries=0)
    batches = [b"".join(_line(batch * 10 + i, f"b{batch}-c{i}") for i in range(1, 3)) for batch in range(1, 4)]

    job_ids = await asyncio.gather(*(client.create_batch_job(as_async_iter([batch])) for batch in batches))

    assert len(job_ids) == 3
    assert peak_in_flight == 2
    all_texts: set[str] = set()
    for job_id in job_ids:
        for line in b"".join(await alist(client.fetch_batch_output(BatchOutputId(job_id)))).splitlines():
            result = CODEC.decode_result(line)
            assert isinstance(result, BatchItemSuccess)
            all_texts.add(result.text)
    assert all_texts == {"B1-C1", "B1-C2", "B2-C1", "B2-C2", "B3-C1", "B3-C2"}


async def test_extra_provider_fields_are_forwarded_in_request_body() -> None:
    from src.translations.codecs.registry import get_codec

    store = MemoryObjectStore()
    sent: list[dict] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        sent.append(body)
        return httpx2.Response(200, json=_completion("ok"))

    codec = get_codec("qwen3.5-plus")
    line = codec.encode_request(
        BatchItem(
            key=TranslationDataKey(UUID(int=1), "chapter"),
            request=InferenceRequest(
                model="qwen3.5-plus",
                messages=(InferenceMessage(role="user", content="hello"),),
                max_output_tokens=64,
            ),
        )
    )
    client = _client(handle, store)
    job_id = await client.create_batch_job(as_async_iter([line]))

    (raw_result,) = b"".join(await alist(client.fetch_batch_output(BatchOutputId(job_id)))).splitlines()
    result = codec.decode_result(raw_result)
    assert isinstance(result, BatchItemSuccess) and result.text == "ok"
    assert sent == [
        {
            "model": "qwen3.5-plus",
            "messages": [{"role": "user", "content": "hello"}],
            "max_tokens": 64,
            "enable_thinking": False,
        }
    ]


async def test_cleanup_batch_job_deletes_only_sync_batch_objects() -> None:
    from src.translations.clients.batch_jobs import BatchJobId

    store = MemoryObjectStore()
    client = _client(lambda request: httpx2.Response(200, json=_completion("ok")), store)
    job_id = await client.create_batch_job(as_async_iter([_line(1, "hello")]))
    store.objects["translations/keep-me"] = b"keep"

    assert job_id in store.objects
    await client.cleanup_batch_job(job_id)
    assert job_id not in store.objects

    # Idempotent when already deleted and ignores non-sync-batch keys.
    await client.cleanup_batch_job(job_id)
    await client.cleanup_batch_job(BatchJobId("translations/keep-me"))
    assert store.objects["translations/keep-me"] == b"keep"
