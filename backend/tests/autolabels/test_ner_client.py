import json
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx2
import pytest

from src.autolabels.ner.catalog import NerModelCatalogCache, get_catalog_availability, validate_ner_params
from src.autolabels.ner.client import NerClient
from src.autolabels.ner.exceptions import (
    NerBatchNotFoundError,
    NerRequestError,
    NerUnavailableError,
    NerValidationError,
)
from src.autolabels.ner.schemas import NerBatchItemPayload

CLUENER_SCHEMA: dict[str, Any] = {
    "$defs": {"SepPriority": {"enum": [1, 2, 3], "type": "integer"}},
    "additionalProperties": False,
    "properties": {
        "chunkSize": {"default": 500, "exclusiveMinimum": 0, "maximum": 512, "type": "integer"},
        "separators": {
            "additionalProperties": {"$ref": "#/$defs/SepPriority"},
            "propertyNames": {"maxLength": 1, "minLength": 1, "type": "string"},
            "type": "object",
        },
        "forceChunk": {"default": False, "type": "boolean"},
    },
    "type": "object",
}

DO_NOTHING_SCHEMA: dict[str, Any] = {
    "additionalProperties": False,
    "properties": {},
    "type": "object",
}


def _models_payload(*, include_extra: bool = False) -> dict[str, Any]:
    models: list[dict[str, Any]] = [
        {
            "name": "cluener",
            "label": "CLUENER",
            "description": "Chinese NER",
            "paramsSchema": CLUENER_SCHEMA,
        },
        {
            "name": "do_nothing",
            "label": "Do Nothing",
            "description": "No-op model",
            "paramsSchema": DO_NOTHING_SCHEMA,
        },
    ]
    if include_extra:
        models.append(
            {
                "name": "gliner",
                "label": "GLiNER",
                "description": "Zero-shot NER",
                "paramsSchema": DO_NOTHING_SCHEMA,
            }
        )
    return {"models": models}


async def _yield_items(items: list[NerBatchItemPayload]) -> AsyncIterator[NerBatchItemPayload]:
    for item in items:
        yield item


async def test_catalog_unconfigured_returns_not_configured() -> None:
    client = NerClient(base_url="")
    cache = NerModelCatalogCache(client)

    availability = await get_catalog_availability(cache)
    assert availability.available is False
    assert availability.reason == "not_configured"
    assert availability.models == []

    with pytest.raises(NerUnavailableError) as exc_info:
        await validate_ner_params(cache, "cluener", {})
    assert exc_info.value.reason == "not_configured"


async def test_catalog_caches_with_ttl_and_revalidates_etag() -> None:
    now = 100.0
    calls: list[str | None] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        assert request.url.path == "/models"
        assert request.headers.get("authorization") == "Bearer secret-token"
        inm = request.headers.get("if-none-match")
        calls.append(inm)
        if inm == '"etag-v1"':
            return httpx2.Response(304, headers={"ETag": '"etag-v1"'})
        return httpx2.Response(200, json=_models_payload(), headers={"ETag": '"etag-v1"'})

    client = NerClient(
        base_url="http://ner-api.test",
        api_key="secret-token",
        transport=httpx2.MockTransport(handler),
    )
    cache = NerModelCatalogCache(client, ttl_seconds=60.0, clock=lambda: now)

    first = await get_catalog_availability(cache)
    assert first.available is True
    assert [m.name for m in first.models] == ["cluener", "do_nothing"]
    assert calls == [None]

    now = 130.0
    second = await get_catalog_availability(cache)
    assert second.available is True
    assert calls == [None]

    now = 170.0
    third = await get_catalog_availability(cache)
    assert third.available is True
    assert [m.name for m in third.models] == ["cluener", "do_nothing"]
    assert calls == [None, '"etag-v1"']


async def test_catalog_unreachable_returns_unreachable() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("connection refused")

    client = NerClient(base_url="http://ner-api.test", transport=httpx2.MockTransport(handler))
    cache = NerModelCatalogCache(client)

    availability = await get_catalog_availability(cache)
    assert availability.available is False
    assert availability.reason == "unreachable"
    assert availability.models == []


async def test_catalog_validates_draft_2020_12_and_refreshes_once_on_miss() -> None:
    now = 0.0
    include_extra = False
    requests = 0

    def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal requests
        requests += 1
        return httpx2.Response(200, json=_models_payload(include_extra=include_extra))

    client = NerClient(base_url="http://ner-api.test", transport=httpx2.MockTransport(handler))
    cache = NerModelCatalogCache(client, ttl_seconds=300.0, clock=lambda: now)

    assert await validate_ner_params(
        cache, "cluener", {"chunkSize": 256, "separators": {"\n": 1}, "forceChunk": True}
    ) == {
        "chunkSize": 256,
        "separators": {"\n": 1},
        "forceChunk": True,
    }
    assert requests == 1

    with pytest.raises(NerValidationError, match="chunkSize"):
        await validate_ner_params(cache, "cluener", {"chunkSize": 0})
    assert requests == 2

    with pytest.raises(NerValidationError, match="separators"):
        await validate_ner_params(cache, "cluener", {"separators": {"ab": 1}})

    with pytest.raises(NerValidationError):
        await validate_ner_params(cache, "cluener", {"unknownField": True})

    # New model added on ner-api side is discovered via single force-refresh on cache miss.
    include_extra = True
    prev_requests = requests
    assert await validate_ner_params(cache, "gliner", {}) == {}
    assert requests == prev_requests + 1


async def test_create_batch_streams_jsonl_and_maps_errors() -> None:
    batch_id = uuid.uuid4()
    captured_body = b""
    captured_headers: dict[str, str] = {}

    async def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal captured_body, captured_headers
        captured_headers = dict(request.headers)
        captured_body = await request.aread()
        if request.headers.get("idempotency-key") == "bad":
            return httpx2.Response(422, json={"detail": "Line 1: invalid params"})
        if request.headers.get("idempotency-key") == "boom":
            return httpx2.Response(503, text="unavailable")
        return httpx2.Response(202, json={"batchId": str(batch_id), "status": "queued", "total": 2})

    client = NerClient(
        base_url="http://ner-api.test",
        api_key="key-123",
        transport=httpx2.MockTransport(handler),
    )

    items = [
        NerBatchItemPayload(id="row-1", model_name="do_nothing", params={}, text="first"),
        NerBatchItemPayload(id="row-2", model_name="cluener", params={"chunkSize": 200}, text="second"),
    ]
    created = await client.create_batch(_yield_items(items), idempotency_key="run-1:1")
    assert created.batch_id == batch_id
    assert created.status == "queued"
    assert created.total == 2
    assert captured_headers["content-type"] == "application/x-ndjson"
    assert captured_headers["idempotency-key"] == "run-1:1"
    assert captured_headers["authorization"] == "Bearer key-123"
    parsed_lines = [json.loads(line) for line in captured_body.decode("utf-8").splitlines()]
    assert parsed_lines == [
        {"id": "row-1", "modelName": "do_nothing", "params": {}, "text": "first"},
        {"id": "row-2", "modelName": "cluener", "params": {"chunkSize": 200}, "text": "second"},
    ]

    with pytest.raises(NerValidationError, match="422"):
        await client.create_batch(_yield_items(items), idempotency_key="bad")

    with pytest.raises(NerRequestError) as exc_info:
        await client.create_batch(_yield_items(items), idempotency_key="boom")
    assert exc_info.value.status_code == 503


async def test_iter_batch_results_and_delete_batch() -> None:
    batch_id = uuid.uuid4()
    missing_id = uuid.uuid4()
    conflict_id = uuid.uuid4()

    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.method == "GET" and request.url.path == f"/batches/{batch_id}/results":
            assert request.url.params["afterSeq"] == "3"
            body = (
                json.dumps(
                    {
                        "seq": 4,
                        "id": "al-4",
                        "status": "done",
                        "labels": [
                            {"word": "Lin", "start": 0, "end": 3, "score": 0.95, "entityGroup": "name"},
                        ],
                        "warnings": [],
                        "error": None,
                    }
                )
                + "\n"
                + json.dumps(
                    {
                        "seq": 5,
                        "id": "al-5",
                        "status": "failed",
                        "labels": [],
                        "warnings": [],
                        "error": "chunk too large",
                    }
                )
                + "\n"
            )
            return httpx2.Response(200, content=body.encode("utf-8"), headers={"Content-Type": "application/x-ndjson"})
        if request.method == "GET" and request.url.path == f"/batches/{missing_id}/results":
            return httpx2.Response(404, json={"detail": "Batch not found"})
        if request.method == "DELETE" and request.url.path == f"/batches/{batch_id}":
            return httpx2.Response(204)
        if request.method == "DELETE" and request.url.path == f"/batches/{missing_id}":
            return httpx2.Response(404)
        if request.method == "DELETE" and request.url.path == f"/batches/{conflict_id}":
            return httpx2.Response(409)
        return httpx2.Response(500)

    client = NerClient(base_url="http://ner-api.test", transport=httpx2.MockTransport(handler))

    results = [item async for item in client.iter_batch_results(batch_id, after_seq=3)]
    assert len(results) == 2
    assert results[0].seq == 4
    assert results[0].id == "al-4"
    assert results[0].status == "done"
    assert results[0].labels[0].entity_group == "name"
    assert results[1].seq == 5
    assert results[1].status == "failed"
    assert results[1].error == "chunk too large"

    with pytest.raises(NerBatchNotFoundError):
        _ = [item async for item in client.iter_batch_results(missing_id, after_seq=0)]

    assert await client.delete_batch(batch_id) is True
    assert await client.delete_batch(missing_id) is False
    assert await client.delete_batch(conflict_id) is False
