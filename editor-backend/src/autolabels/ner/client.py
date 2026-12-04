import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Literal

import httpx2
from pydantic import ValidationError

from src.autolabels.ner.config import ner_settings
from src.autolabels.ner.exceptions import (
    NerBatchConflictError,
    NerBatchNotFoundError,
    NerRequestError,
    NerUnavailableError,
    NerValidationError,
)
from src.autolabels.ner.schemas import (
    NerBatchItemPayload,
    NerBatchStatusResponse,
    NerCreateBatchResponse,
    NerItemResult,
    NerModelCatalogEntry,
    NerModelsResponse,
)


@dataclass(frozen=True)
class ModelsFetched:
    models: list[NerModelCatalogEntry]
    etag: str | None


@dataclass(frozen=True)
class ModelsNotModified:
    etag: str | None


ModelsFetchResult = ModelsFetched | ModelsNotModified


def _format_http_error(response: httpx2.Response) -> str:
    detail = response.text.strip()[:512]
    if detail:
        return f"NER service returned HTTP {response.status_code}: {detail}"
    return f"NER service returned HTTP {response.status_code}."


async def _encode_jsonl(items: AsyncIterator[NerBatchItemPayload]) -> AsyncIterator[bytes]:
    async for item in items:
        yield (item.model_dump_json(by_alias=True) + "\n").encode("utf-8")


class NerClient:
    def __init__(
        self,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        transport: httpx2.AsyncBaseTransport | None = None,
        timeout: float | None = None,
    ) -> None:
        self._base_url = base_url
        self._api_key = api_key
        self._transport = transport
        self._timeout = timeout

    @property
    def base_url(self) -> str:
        raw = self._base_url if self._base_url is not None else ner_settings.NER_API_URL
        return raw.strip()

    @property
    def api_key(self) -> str:
        raw = self._api_key if self._api_key is not None else ner_settings.NER_API_KEY
        return raw.strip()

    @property
    def is_configured(self) -> bool:
        return bool(self.base_url)

    def _client(self, *, extra_headers: dict[str, str] | None = None) -> httpx2.AsyncClient:
        if not self.is_configured:
            raise NerUnavailableError("not_configured", "NER service is not configured.")
        effective_timeout = self._timeout if self._timeout is not None else ner_settings.NER_HTTP_TIMEOUT_SECONDS
        headers: dict[str, str] = {"Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        if extra_headers:
            headers.update(extra_headers)
        return httpx2.AsyncClient(
            base_url=self.base_url.rstrip("/") + "/",
            headers=headers,
            timeout=effective_timeout,
            transport=self._transport,
            follow_redirects=False,
        )

    async def fetch_models(self, *, etag: str | None = None) -> ModelsFetchResult:
        """Fetch the NER model catalog with optional ETag conditional revalidation.

        Args:
            etag: Previously cached ETag sent in `If-None-Match`.

        Returns:
            `ModelsFetched` on HTTP 200 with the parsed catalog and response ETag,
            or `ModelsNotModified` on HTTP 304 when the cached catalog is still current.

        Raises:
            NerUnavailableError: If `NER_API_URL` is unset (`not_configured`) or
                the NER service cannot be reached or returns an invalid response (`unreachable`).
        """
        extra_headers = {"If-None-Match": etag} if etag else None
        try:
            async with self._client(extra_headers=extra_headers) as client:
                response = await client.get("models")
        except httpx2.HTTPError as exc:
            raise NerUnavailableError("unreachable", f"Failed to reach NER service: {exc}") from exc

        if response.status_code == 304:
            return ModelsNotModified(etag=response.headers.get("etag") or etag)
        if response.status_code >= 300:
            raise NerUnavailableError("unreachable", _format_http_error(response))

        try:
            payload = NerModelsResponse.model_validate_json(response.content)
        except ValidationError as exc:
            raise NerUnavailableError("unreachable", "NER service returned an invalid models catalog.") from exc

        return ModelsFetched(models=list(payload.models), etag=response.headers.get("etag"))

    async def create_batch(
        self,
        items: AsyncIterator[NerBatchItemPayload],
        *,
        idempotency_key: str,
    ) -> NerCreateBatchResponse:
        headers = {
            "Content-Type": "application/x-ndjson",
            "Idempotency-Key": idempotency_key,
        }
        try:
            async with self._client(extra_headers=headers) as client:
                response = await client.post("batches", content=_encode_jsonl(items))
        except httpx2.HTTPError as exc:
            raise NerRequestError(f"Failed to submit batch to NER service: {exc}") from exc

        if response.status_code == 422:
            raise NerValidationError(_format_http_error(response))
        if response.status_code >= 300:
            raise NerRequestError(_format_http_error(response), status_code=response.status_code)

        try:
            return NerCreateBatchResponse.model_validate_json(response.content)
        except ValidationError as exc:
            raise NerRequestError("NER service returned an invalid batch creation response.") from exc

    async def get_batch_status(self, batch_id: uuid.UUID) -> NerBatchStatusResponse:
        try:
            async with self._client() as client:
                response = await client.get(f"batches/{batch_id}")
        except httpx2.HTTPError as exc:
            raise NerRequestError(f"Failed to fetch NER batch status: {exc}") from exc

        if response.status_code == 404:
            raise NerBatchNotFoundError(f"NER batch {batch_id} was not found.")
        if response.status_code >= 300:
            raise NerRequestError(_format_http_error(response), status_code=response.status_code)

        try:
            return NerBatchStatusResponse.model_validate_json(response.content)
        except ValidationError as exc:
            raise NerRequestError("NER service returned an invalid batch status response.") from exc

    async def _post_batch_action(
        self,
        batch_id: uuid.UUID,
        action: Literal["pause", "resume", "cancel"],
    ) -> NerBatchStatusResponse:
        try:
            async with self._client() as client:
                response = await client.post(f"batches/{batch_id}/{action}")
        except httpx2.HTTPError as exc:
            raise NerRequestError(f"Failed to {action} NER batch: {exc}") from exc

        if response.status_code == 404:
            raise NerBatchNotFoundError(f"NER batch {batch_id} was not found.")
        if response.status_code == 409:
            raise NerBatchConflictError(_format_http_error(response))
        if response.status_code >= 300:
            raise NerRequestError(_format_http_error(response), status_code=response.status_code)

        try:
            return NerBatchStatusResponse.model_validate_json(response.content)
        except ValidationError as exc:
            raise NerRequestError(f"NER service returned an invalid {action} response.") from exc

    async def pause_batch(self, batch_id: uuid.UUID) -> NerBatchStatusResponse:
        return await self._post_batch_action(batch_id, "pause")

    async def resume_batch(self, batch_id: uuid.UUID) -> NerBatchStatusResponse:
        return await self._post_batch_action(batch_id, "resume")

    async def cancel_batch(self, batch_id: uuid.UUID) -> NerBatchStatusResponse:
        return await self._post_batch_action(batch_id, "cancel")

    async def iter_batch_results(
        self,
        batch_id: uuid.UUID,
        *,
        after_seq: int = 0,
    ) -> AsyncIterator[NerItemResult]:
        try:
            async with (
                self._client(extra_headers={"Accept": "application/x-ndjson"}) as client,
                client.stream("GET", f"batches/{batch_id}/results", params={"afterSeq": after_seq}) as response,
            ):
                if response.status_code == 404:
                    raise NerBatchNotFoundError(f"NER batch {batch_id} was not found.")
                if response.status_code >= 300:
                    await response.aread()
                    raise NerRequestError(_format_http_error(response), status_code=response.status_code)

                async for line in response.aiter_lines():
                    stripped = line.strip()
                    if not stripped:
                        continue
                    try:
                        yield NerItemResult.model_validate_json(stripped)
                    except ValidationError as exc:
                        raise NerRequestError("NER service returned an invalid batch result item.") from exc
        except httpx2.HTTPError as exc:
            raise NerRequestError(f"Failed to stream NER batch results: {exc}") from exc

    async def delete_batch(self, batch_id: uuid.UUID) -> bool:
        try:
            async with self._client() as client:
                response = await client.delete(f"batches/{batch_id}")
        except httpx2.HTTPError as exc:
            raise NerRequestError(f"Failed to delete NER batch: {exc}") from exc

        if response.status_code == 204:
            return True
        if response.status_code in (404, 409):
            return False
        raise NerRequestError(_format_http_error(response), status_code=response.status_code)
