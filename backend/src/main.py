"""
This is the main endpoint for the application.
"""

import logging

from fastapi import FastAPI

from src.auth.router import router as auth_router
from src.autolabels.router import router as autolabel_router
from src.config import app_settings, log_settings
from src.editing.router import router as editing_router
from src.filters.router import router as filter_router
from src.labels.router import router as label_router
from src.languages.router import router as language_router
from src.memory.agent.router import router as memory_agent_router
from src.memory.plugins.conventions.router import router as conventions_router
from src.memory.plugins.glossary.router import router as glossary_memory_router
from src.memory.plugins.translations.router import router as term_translations_router
from src.memory.router import router as memory_router
from src.novels.router import router as novel_router
from src.publishing.router import router as publishing_router
from src.requests.router import router as requests_router
from src.translations.router import router as translations_router

logger = logging.getLogger("src")
if log_settings.LOG_LEVEL == "DEBUG":
    logger.setLevel(logging.DEBUG)
elif log_settings.LOG_LEVEL == "INFO":
    logger.setLevel(logging.INFO)
elif log_settings.LOG_LEVEL == "WARNING":
    logger.setLevel(logging.WARNING)
elif log_settings.LOG_LEVEL == "ERROR":
    logger.setLevel(logging.ERROR)

formatter = logging.Formatter("%(asctime)s - %(name)s - %(levelname)s - %(message)s")

ch = logging.StreamHandler()
ch.setLevel(logging.DEBUG)
ch.setFormatter(formatter)
logger.addHandler(ch)


def create_app(*, enable_docs: bool = app_settings.ENABLE_DOCS) -> FastAPI:
    application = FastAPI(
        docs_url="/docs" if enable_docs else None,
        redoc_url="/redoc" if enable_docs else None,
        openapi_url="/openapi.json" if enable_docs else None,
    )

    @application.get("/healthz", include_in_schema=False)
    def healthz() -> dict[str, str]:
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
