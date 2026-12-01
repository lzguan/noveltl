import asyncio
import time
from collections.abc import Callable, Mapping
from types import MappingProxyType
from typing import Any

from jsonschema import Draft202012Validator, ValidationError

from src.autolabels.ner.client import ModelsFetched, NerClient
from src.autolabels.ner.config import ner_settings
from src.autolabels.ner.exceptions import NerUnavailableError, NerValidationError
from src.autolabels.ner.schemas import NerCatalogAvailability, NerModelCatalogEntry


def _format_schema_error(error: ValidationError) -> str:
    path = ".".join(str(part) for part in error.absolute_path)
    if path:
        return f"Invalid parameter '{path}': {error.message}"
    return f"Invalid model parameters: {error.message}"


class NerModelCatalogCache:
    def __init__(
        self,
        client: NerClient,
        *,
        ttl_seconds: float | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._client = client
        self._ttl_seconds = ttl_seconds
        self._clock = clock
        self._lock = asyncio.Lock()
        self._models: Mapping[str, NerModelCatalogEntry] | None = None
        self._etag: str | None = None
        self._expires_at: float = 0.0

    @property
    def ttl_seconds(self) -> float:
        return self._ttl_seconds if self._ttl_seconds is not None else ner_settings.NER_MODELS_CACHE_TTL_SECONDS

    @property
    def is_fresh(self) -> bool:
        return self._models is not None and self._clock() < self._expires_at

    def invalidate(self) -> None:
        self._models = None
        self._etag = None
        self._expires_at = 0.0

    async def get_models(self, *, force_refresh: bool = False) -> Mapping[str, NerModelCatalogEntry]:
        if not self._client.is_configured:
            self.invalidate()
            raise NerUnavailableError("not_configured", "NER service is not configured.")

        if not force_refresh and self.is_fresh:
            assert self._models is not None
            return self._models

        async with self._lock:
            if not force_refresh and self.is_fresh:
                assert self._models is not None
                return self._models

            etag = self._etag if self._models is not None else None
            result = await self._client.fetch_models(etag=etag)
            if isinstance(result, ModelsFetched):
                self._models = MappingProxyType({model.name: model for model in result.models})
            assert self._models is not None
            self._etag = result.etag
            self._expires_at = self._clock() + self.ttl_seconds
            return self._models


async def get_catalog_availability(
    cache: NerModelCatalogCache,
    *,
    force_refresh: bool = False,
) -> NerCatalogAvailability:
    try:
        models = await cache.get_models(force_refresh=force_refresh)
    except NerUnavailableError as exc:
        return NerCatalogAvailability(available=False, reason=exc.reason, models=[])
    return NerCatalogAvailability(available=True, reason=None, models=list(models.values()))


def validate_params_against_models(
    models: Mapping[str, NerModelCatalogEntry],
    model_name: str,
    params: dict[str, Any],
) -> None:
    entry = models.get(model_name)
    if entry is None:
        raise NerValidationError(f"Unknown NER model '{model_name}'.")

    validator = Draft202012Validator(entry.params_schema)
    errors = sorted(validator.iter_errors(params), key=lambda err: [str(p) for p in err.absolute_path])
    if errors:
        raise NerValidationError(_format_schema_error(errors[0]))


async def validate_ner_params(
    cache: NerModelCatalogCache,
    model_name: str,
    params: dict[str, Any],
) -> dict[str, Any]:
    was_cached = cache.is_fresh
    models = await cache.get_models(force_refresh=False)
    try:
        validate_params_against_models(models, model_name, params)
        return params
    except NerValidationError:
        if not was_cached:
            raise

    refreshed_models = await cache.get_models(force_refresh=True)
    validate_params_against_models(refreshed_models, model_name, params)
    return params
