from collections.abc import Callable
from functools import lru_cache

from src.translations.clients.batch_jobs import BatchJobClient
from src.translations.types import ModelName


@lru_cache
def _qwen_client_factory() -> BatchJobClient:
    # API processes import the registry to dispatch tasks, but only workers
    # resolving a client need the provider SDK and credentials.
    from src.translations.clients.qwen_client import QwenClient
    from src.translations.config import qwen_settings

    return QwenClient(
        api_key=qwen_settings.QWEN_API_KEY,
        base_url=qwen_settings.QWEN_API_URL,
        max_concurrency=qwen_settings.QWEN_SUBMIT_MAX_CONCURRENCY,
        max_retries=qwen_settings.QWEN_SUBMIT_MAX_RETRIES,
    )


@lru_cache
def _qwen_sync_client_factory() -> BatchJobClient:
    from openai import AsyncOpenAI

    from src.files.dependencies import get_async_object_store
    from src.translations.clients.sync_client import SyncChatClient
    from src.translations.config import qwen_settings

    return SyncChatClient(
        lambda: AsyncOpenAI(api_key=qwen_settings.QWEN_API_KEY, base_url=qwen_settings.QWEN_API_URL),
        get_async_object_store(),
        provider_models={"qwen-flash-sync": "qwen-flash"},
        max_concurrency=qwen_settings.QWEN_SYNC_MAX_CONCURRENCY,
    )


@lru_cache
def _openrouter_client_factory() -> BatchJobClient:
    from src.translations.clients.openrouter_client import OpenRouterClient
    from src.translations.config import openrouter_settings

    return OpenRouterClient(
        api_key=openrouter_settings.OPENROUTER_API_KEY, base_url=openrouter_settings.OPENROUTER_API_URL
    )


# Factories resolve provider dependencies on first use in each process.
BATCH_CLIENT_FACTORIES: dict[ModelName, Callable[[], BatchJobClient]] = {
    "qwen3.5-plus": _qwen_sync_client_factory,
    "qwen-plus": _qwen_client_factory,
    "qwen-flash": _qwen_client_factory,
    "qwen-flash-sync": _qwen_sync_client_factory,
    "deepseek/deepseek-v4.1-flash": _openrouter_client_factory,
}


def get_batch_client(model: ModelName) -> BatchJobClient:
    try:
        factory = BATCH_CLIENT_FACTORIES[model]
    except KeyError:
        raise ValueError(f"No batch client registered for model {model!r}") from None
    return factory()
