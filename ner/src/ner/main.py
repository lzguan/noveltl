import asyncio
import codecs
import hashlib
import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response, status
from fastapi import Path as ApiPath
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.requests import ClientDisconnect

from ner.auth import make_api_key_verifier
from ner.config import ner_settings
from ner.database import AsyncSessionLocal
from ner.params import MODEL_SPECS
from ner.schemas import BatchStatusResponse, CreateBatchResponse, HealthResponse, ModelCatalogEntry, ModelsResponse
from ner.store import (
    BatchConflictError,
    BatchNotFoundError,
    BatchValidationError,
    cancel_batch,
    check_db_ready,
    delete_batch,
    fetch_contiguous_results_page,
    get_batch_status,
    ingest_batch_jsonl,
    pause_batch,
    resume_batch,
)

RESULTS_PAGE_SIZE = 200


def _build_models_catalog() -> tuple[ModelsResponse, str]:
    payload = ModelsResponse(
        models=[
            ModelCatalogEntry(
                name=spec.name,
                label=spec.label,
                description=spec.description,
                params_schema=spec.params_model.model_json_schema(by_alias=True),
            )
            for spec in MODEL_SPECS
        ]
    )
    digest = hashlib.sha256(payload.model_dump_json(by_alias=True).encode("utf-8")).hexdigest()[:16]
    return payload, f'"{digest}"'


async def _iter_request_lines(request: Request, *, chunk_timeout: float) -> AsyncGenerator[str]:
    stream_iter = request.stream().__aiter__()
    decoder = codecs.getincrementaldecoder("utf-8")()
    buf = ""
    while True:
        try:
            chunk = await asyncio.wait_for(stream_iter.__anext__(), timeout=chunk_timeout)
        except StopAsyncIteration:
            break
        if not chunk:
            continue
        buf += decoder.decode(chunk, final=False)
        while "\n" in buf:
            line, buf = buf.split("\n", 1)
            yield line
    buf += decoder.decode(b"", final=True)
    if buf:
        yield buf


def create_app(
    *,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    api_key: str | None = None,
    upload_chunk_timeout: float | None = None,
) -> FastAPI:
    effective_api_key = api_key if api_key is not None else ner_settings.NER_API_KEY
    effective_chunk_timeout = (
        upload_chunk_timeout if upload_chunk_timeout is not None else ner_settings.NER_UPLOAD_CHUNK_TIMEOUT_SECONDS
    )
    verify_api_key = make_api_key_verifier(effective_api_key)
    models_payload, models_etag = _build_models_catalog()

    def get_session_factory() -> async_sessionmaker[AsyncSession]:
        return session_factory if session_factory is not None else AsyncSessionLocal

    async def get_db() -> AsyncGenerator[AsyncSession]:
        async with get_session_factory()() as db:
            yield db

    app = FastAPI(title="NovelTL NER API", version="0.1.0")

    @app.middleware("http")
    async def cache_control_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        response = await call_next(request)
        if request.url.path != "/models":
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/health", response_model=HealthResponse, operation_id="health")
    async def health(db: Annotated[AsyncSession, Depends(get_db)]) -> HealthResponse:
        try:
            await check_db_ready(db)
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Database unavailable",
            ) from exc
        return HealthResponse(ok=True)

    @app.get(
        "/models",
        response_model=ModelsResponse,
        dependencies=[Depends(verify_api_key)],
        operation_id="listModels",
    )
    async def list_models(
        response: Response,
        if_none_match: Annotated[str | None, Header(alias="If-None-Match")] = None,
    ) -> ModelsResponse | Response:
        headers = {"ETag": models_etag, "Cache-Control": "no-cache"}
        if if_none_match is not None:
            candidates = {tag.strip() for tag in if_none_match.split(",")}
            if "*" in candidates or models_etag in candidates or f"W/{models_etag}" in candidates:
                return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=headers)
        for key, value in headers.items():
            response.headers[key] = value
        return models_payload

    @app.post(
        "/batches",
        response_model=CreateBatchResponse,
        status_code=status.HTTP_202_ACCEPTED,
        dependencies=[Depends(verify_api_key)],
        operation_id="createBatch",
    )
    async def create_batch(
        request: Request,
        db: Annotated[AsyncSession, Depends(get_db)],
        idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key", min_length=1, max_length=256)] = None,
    ) -> CreateBatchResponse:
        lines = _iter_request_lines(request, chunk_timeout=effective_chunk_timeout)
        try:
            batch_id, batch_status, total = await ingest_batch_jsonl(
                db,
                lines,
                idempotency_key=idempotency_key,
            )
        except BatchValidationError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc
        except UnicodeDecodeError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Request body must be valid UTF-8 JSONL.",
            ) from exc
        except TimeoutError as exc:
            raise HTTPException(
                status_code=status.HTTP_408_REQUEST_TIMEOUT,
                detail="Timed out waiting for upload stream chunk.",
            ) from exc
        except ClientDisconnect as exc:
            raise HTTPException(status_code=499, detail="Client disconnected during upload.") from exc

        return CreateBatchResponse(batch_id=batch_id, status=batch_status, total=total)

    @app.get(
        "/batches/{batchId}",
        response_model=BatchStatusResponse,
        dependencies=[Depends(verify_api_key)],
        operation_id="getBatch",
    )
    async def get_batch(
        batch_id: Annotated[uuid.UUID, ApiPath(alias="batchId")],
        db: Annotated[AsyncSession, Depends(get_db)],
    ) -> BatchStatusResponse:
        status_resp = await get_batch_status(db, batch_id)
        if status_resp is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Batch not found")
        return status_resp

    @app.post(
        "/batches/{batchId}/pause",
        response_model=BatchStatusResponse,
        dependencies=[Depends(verify_api_key)],
        operation_id="pauseBatch",
    )
    async def pause_batch_endpoint(
        batch_id: Annotated[uuid.UUID, ApiPath(alias="batchId")],
        db: Annotated[AsyncSession, Depends(get_db)],
    ) -> BatchStatusResponse:
        try:
            return await pause_batch(db, batch_id)
        except BatchNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except BatchConflictError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    @app.post(
        "/batches/{batchId}/resume",
        response_model=BatchStatusResponse,
        dependencies=[Depends(verify_api_key)],
        operation_id="resumeBatch",
    )
    async def resume_batch_endpoint(
        batch_id: Annotated[uuid.UUID, ApiPath(alias="batchId")],
        db: Annotated[AsyncSession, Depends(get_db)],
    ) -> BatchStatusResponse:
        try:
            return await resume_batch(db, batch_id)
        except BatchNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except BatchConflictError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    @app.post(
        "/batches/{batchId}/cancel",
        response_model=BatchStatusResponse,
        dependencies=[Depends(verify_api_key)],
        operation_id="cancelBatch",
    )
    async def cancel_batch_endpoint(
        batch_id: Annotated[uuid.UUID, ApiPath(alias="batchId")],
        db: Annotated[AsyncSession, Depends(get_db)],
    ) -> BatchStatusResponse:
        try:
            return await cancel_batch(db, batch_id)
        except BatchNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @app.get(
        "/batches/{batchId}/results",
        dependencies=[Depends(verify_api_key)],
        operation_id="streamBatchResults",
        responses={200: {"content": {"application/x-ndjson": {}}}},
    )
    async def stream_batch_results(
        batch_id: Annotated[uuid.UUID, ApiPath(alias="batchId")],
        after_seq: Annotated[int, Query(alias="afterSeq", ge=0)] = 0,
    ) -> StreamingResponse:
        factory = get_session_factory()
        try:
            async with factory() as db:
                first_page = await fetch_contiguous_results_page(
                    db,
                    batch_id,
                    after_seq=after_seq,
                    limit=RESULTS_PAGE_SIZE,
                )
        except BatchNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

        async def _generate() -> AsyncGenerator[bytes]:
            page = first_page
            cursor = after_seq
            while page:
                for item in page:
                    yield (item.model_dump_json(by_alias=True) + "\n").encode("utf-8")
                    cursor = item.seq
                if len(page) < RESULTS_PAGE_SIZE:
                    break
                async with factory() as next_db:
                    try:
                        page = await fetch_contiguous_results_page(
                            next_db,
                            batch_id,
                            after_seq=cursor,
                            limit=RESULTS_PAGE_SIZE,
                        )
                    except BatchNotFoundError:
                        break

        return StreamingResponse(_generate(), media_type="application/x-ndjson")

    @app.delete(
        "/batches/{batchId}",
        status_code=status.HTTP_204_NO_CONTENT,
        dependencies=[Depends(verify_api_key)],
        operation_id="deleteBatch",
    )
    async def delete_batch_endpoint(
        batch_id: Annotated[uuid.UUID, ApiPath(alias="batchId")],
        db: Annotated[AsyncSession, Depends(get_db)],
    ) -> Response:
        try:
            await delete_batch(db, batch_id)
        except BatchNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except BatchConflictError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    return app


app = create_app()


def run() -> None:
    import uvicorn

    uvicorn.run("ner.main:app", host="0.0.0.0", port=8000)
