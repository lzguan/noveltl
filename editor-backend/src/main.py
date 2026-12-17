"""
This is the main endpoint for the application.
"""

import logging
import time
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.exception_handlers import http_exception_handler
from starlette.exceptions import HTTPException as StarletteHTTPException

from src.auth.router import router as auth_router
from src.autolabels.router import router as autolabel_router
from src.config import app_settings
from src.database import async_engine, engine
from src.editing.router import router as editing_router
from src.filters.router import router as filter_router
from src.labels.router import router as label_router
from src.languages.router import router as language_router
from src.logging_config import configure_logging
from src.memory.agent.router import router as memory_agent_router
from src.memory.plugins.conventions.router import router as conventions_router
from src.memory.plugins.glossary.router import router as glossary_memory_router
from src.memory.plugins.translations.router import router as term_translations_router
from src.memory.router import router as memory_router
from src.novels.router import router as novel_router
from src.publishing.router import router as publishing_router
from src.requests.redis_conn import get_redis_for_ttl_cache_async
from src.requests.router import router as requests_router
from src.schemas import DetailHTTPErrorResponse
from src.translations.router import router as translations_router

configure_logging()
logger = logging.getLogger(__name__)
SLOW_REQUEST_THRESHOLD_SECONDS = 2.0


def _unauthorized_response() -> dict[str, Any]:
    return {
        "description": "Unauthorized",
        "content": {
            "application/json": {
                "schema": {"$ref": "#/components/schemas/DetailHTTPErrorResponse"},
            }
        },
    }


class _EditorFastAPI(FastAPI):
    def openapi(self) -> dict[str, Any]:
        if self.openapi_schema is not None:
            return self.openapi_schema
        schema = super().openapi()
        components = schema.setdefault("components", {})
        schemas = components.setdefault("schemas", {})
        schemas.setdefault(
            "DetailHTTPErrorResponse",
            DetailHTTPErrorResponse.model_json_schema(by_alias=True),
        )
        for path_item in schema.get("paths", {}).values():
            if not isinstance(path_item, dict):
                continue
            for operation in path_item.values():
                if not isinstance(operation, dict) or not operation.get("security"):
                    continue
                responses = operation.setdefault("responses", {})
                if "401" not in responses:
                    responses["401"] = _unauthorized_response()
        self.openapi_schema = schema
        return schema


@asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncGenerator[None]:
    yield
    await async_engine.dispose()
    engine.dispose()
    await get_redis_for_ttl_cache_async().aclose()


def create_app(*, enable_docs: bool = app_settings.ENABLE_DOCS) -> FastAPI:
    application = _EditorFastAPI(
        docs_url="/docs" if enable_docs else None,
        redoc_url="/redoc" if enable_docs else None,
        openapi_url="/openapi.json" if enable_docs else None,
        lifespan=_lifespan,
    )

    @application.exception_handler(StarletteHTTPException)
    async def log_server_http_exception(request: Request, exc: Exception) -> Response:
        assert isinstance(exc, StarletteHTTPException)
        if exc.status_code >= 500:
            cause = exc.__cause__
            exc_info = (type(cause), cause, cause.__traceback__) if cause is not None else None
            logger.error(
                "HTTP %s %s %s: %s",
                exc.status_code,
                request.method,
                request.url.path,
                exc.detail,
                exc_info=exc_info,
            )
        return await http_exception_handler(request, exc)

    @application.middleware("http")
    async def log_slow_requests(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        started_at = time.monotonic()
        response = await call_next(request)
        elapsed = time.monotonic() - started_at
        if elapsed >= SLOW_REQUEST_THRESHOLD_SECONDS:
            logger.warning(
                "Slow request method=%s path=%s status=%s elapsed=%.2fs",
                request.method,
                request.url.path,
                response.status_code,
                elapsed,
            )
        return response

    @application.get("/healthz", include_in_schema=False)
    def healthz(response: Response) -> dict[str, str]:
        response.headers["Cache-Control"] = "no-store"
        return {"status": "ok"}

    application.include_router(auth_router)
    application.include_router(novel_router)
    application.include_router(label_router)
    application.include_router(autolabel_router)
    application.include_router(language_router)
    application.include_router(editing_router)
    application.include_router(requests_router)
    application.include_router(filter_router)
    application.include_router(memory_router)
    application.include_router(glossary_memory_router)
    application.include_router(term_translations_router)
    application.include_router(conventions_router)
    application.include_router(memory_agent_router)
    application.include_router(translations_router)
    application.include_router(publishing_router)
    return application


app = create_app()

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)
