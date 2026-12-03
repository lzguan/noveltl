from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from src.admin.router import router as admin_router
from src.config import reader_settings
from src.database import get_async_db
from src.ingest.router import router as ingest_router
from src.public.router import router as public_router
from src.schemas import HealthzResponse


def create_app(*, enable_docs: bool = reader_settings.READER_ENABLE_DOCS) -> FastAPI:
    application = FastAPI(
        title="NovelTL Reader API",
        version="0.1.0",
        docs_url="/docs" if enable_docs else None,
        redoc_url="/redoc" if enable_docs else None,
        openapi_url="/openapi.json" if enable_docs else None,
    )

    @application.middleware("http")
    async def private_routes_no_store_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        response = await call_next(request)
        path = request.url.path
        if (
            path == "/ingest"
            or path.startswith("/ingest/")
            or path == "/admin"
            or path.startswith("/admin/")
            or path == "/healthz"
        ):
            response.headers["Cache-Control"] = "no-store"
        return response

    @application.get("/healthz", response_model=HealthzResponse, operation_id="healthz")
    async def healthz(
        db: Annotated[AsyncSession, Depends(get_async_db)],
    ) -> HealthzResponse:
        try:
            await db.execute(text("SELECT 1"))
        except (SQLAlchemyError, OSError) as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Database unavailable",
            ) from exc
        return HealthzResponse(ok=True)

    application.include_router(admin_router)
    application.include_router(ingest_router)
    application.include_router(public_router)
    return application


app = create_app()

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8001)
