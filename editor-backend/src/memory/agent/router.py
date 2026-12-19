from functools import cache
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.auth.dependencies import get_current_user
from src.auth.models import User
from src.database import get_async_db
from src.memory.agent.dispatch.dependencies import get_dispatcher
from src.memory.agent.dispatch.dispatcher import MemoryAgentDispatcher
from src.memory.agent.schemas import (
    CreateMemoryJob,
    MemoryAgentConfig,
    MemoryAgentModelOption,
    MemoryAgentToolsetOption,
    MemoryChapterTask,
    MemoryChapterTaskPage,
    MemoryJob,
    MemoryJobSummaryList,
    MemoryJobSummarySnapshot,
)
from src.memory.agent.service import (
    abort_job,
    create_job,
    delete_job,
    delete_task,
    query_job,
    query_job_summaries,
    query_job_summary,
    query_jobs,
    query_task,
    query_tasks,
    retry_failed_tasks,
    retry_task,
    start_job,
    start_task,
)
from src.memory.agent.types import (
    MODEL_METADATA,
    TOOLSET_METADATA,
    TOOLSET_RESTRICTIONS,
    ToolsetExcludes,
    ToolsetRequires,
)
from src.memory.exceptions import (
    MemoryAgentEnqueueFailedException,
    MemoryChapterTaskNotFoundException,
    MemoryChapterTaskStateException,
    MemoryGroupNotFoundException,
    MemoryJobNotFoundException,
    MemoryJobStateException,
)
from src.memory.types import JobStatus
from src.schemas import DetailHTTPErrorResponse

router = APIRouter(prefix="/memory-agent")


@cache
def get_memory_agent_config() -> MemoryAgentConfig:
    requires = {metadata.name: [] for metadata in TOOLSET_METADATA}
    excludes = {metadata.name: [] for metadata in TOOLSET_METADATA}
    for restriction in TOOLSET_RESTRICTIONS:
        match restriction:
            case ToolsetRequires(toolset=toolset, requirement=requirement):
                requires[toolset].append(requirement)
            case ToolsetExcludes(toolset1=toolset1, toolset2=toolset2):
                excludes[toolset1].append(toolset2)
                excludes[toolset2].append(toolset1)

    return MemoryAgentConfig(
        models=[
            MemoryAgentModelOption(
                name=metadata.name,
                label=metadata.label,
                description=metadata.description,
            )
            for metadata in MODEL_METADATA
        ],
        toolsets=[
            MemoryAgentToolsetOption(
                name=metadata.name,
                label=metadata.label,
                description=metadata.description,
                kind=metadata.kind,
                default_enabled=metadata.default_enabled,
                config_schema=metadata.config_model.model_json_schema(by_alias=True),
                requires=requires[metadata.name],
                excludes=excludes[metadata.name],
            )
            for metadata in TOOLSET_METADATA
        ],
    )


@router.get(
    "/config",
    response_model=MemoryAgentConfig,
    responses={401: {"model": DetailHTTPErrorResponse}},
)
def read_memory_agent_config(
    current_user: Annotated[User, Depends(get_current_user)],
) -> MemoryAgentConfig:
    return get_memory_agent_config()


@router.post(
    "/jobs",
    response_model=MemoryJob,
    status_code=status.HTTP_201_CREATED,
    responses={404: {"model": DetailHTTPErrorResponse}},
)
async def add_memory_job(
    request: CreateMemoryJob,
    db: Annotated[AsyncSession, Depends(get_async_db)],
    current_user: Annotated[User, Depends(get_current_user)],
) -> MemoryJob:
    try:
        return await create_job(
            db,
            current_user,
            request.memory_group_id,
            request.start_chapter_num,
            request.end_chapter_num,
            request.params,
        )
    except MemoryGroupNotFoundException as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get(
    "/jobs",
    response_model=list[MemoryJob],
    responses={404: {"model": DetailHTTPErrorResponse}},
)
async def read_memory_jobs(
    memory_group_id: Annotated[UUID, Query(alias="memoryGroupId")],
    db: Annotated[AsyncSession, Depends(get_async_db)],
    current_user: Annotated[User, Depends(get_current_user)],
) -> list[MemoryJob]:
    try:
        return await query_jobs(db, current_user, memory_group_id)
    except MemoryGroupNotFoundException as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get(
    "/jobs/{memoryJobId}",
    response_model=MemoryJob,
    responses={404: {"model": DetailHTTPErrorResponse}},
)
async def read_memory_job(
    memory_job_id: Annotated[UUID, Path(alias="memoryJobId")],
    db: Annotated[AsyncSession, Depends(get_async_db)],
    current_user: Annotated[User, Depends(get_current_user)],
) -> MemoryJob:
    try:
        return await query_job(db, current_user, memory_job_id)
    except MemoryJobNotFoundException as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get(
    "/job-summaries",
    response_model=MemoryJobSummaryList,
    responses={404: {"model": DetailHTTPErrorResponse}},
)
async def read_memory_job_summaries(
    memory_group_id: Annotated[UUID, Query(alias="memoryGroupId")],
    db: Annotated[AsyncSession, Depends(get_async_db)],
    current_user: Annotated[User, Depends(get_current_user)],
) -> MemoryJobSummaryList:
    try:
        return await query_job_summaries(db, current_user, memory_group_id)
    except MemoryGroupNotFoundException as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get(
    "/job-summaries/{memoryJobId}",
    response_model=MemoryJobSummarySnapshot,
    responses={404: {"model": DetailHTTPErrorResponse}},
)
async def read_memory_job_summary(
    memory_job_id: Annotated[UUID, Path(alias="memoryJobId")],
    db: Annotated[AsyncSession, Depends(get_async_db)],
    current_user: Annotated[User, Depends(get_current_user)],
) -> MemoryJobSummarySnapshot:
    try:
        return await query_job_summary(db, current_user, memory_job_id)
    except MemoryJobNotFoundException as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get(
    "/jobs/{memoryJobId}/tasks",
    response_model=MemoryChapterTaskPage,
    responses={404: {"model": DetailHTTPErrorResponse}},
)
async def read_memory_tasks(
    memory_job_id: Annotated[UUID, Path(alias="memoryJobId")],
    db: Annotated[AsyncSession, Depends(get_async_db)],
    current_user: Annotated[User, Depends(get_current_user)],
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
    task_status: Annotated[JobStatus | None, Query(alias="status")] = None,
) -> MemoryChapterTaskPage:
    try:
        return await query_tasks(db, current_user, memory_job_id, skip, limit, task_status)
    except MemoryJobNotFoundException as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get(
    "/jobs/{memoryJobId}/tasks/{chapterId}",
    response_model=MemoryChapterTask,
    responses={404: {"model": DetailHTTPErrorResponse}},
)
async def read_memory_task(
    memory_job_id: Annotated[UUID, Path(alias="memoryJobId")],
    chapter_id: Annotated[UUID, Path(alias="chapterId")],
    db: Annotated[AsyncSession, Depends(get_async_db)],
    current_user: Annotated[User, Depends(get_current_user)],
    stage_num: Annotated[int, Query(alias="stageNum")] = 0,
) -> MemoryChapterTask:
    try:
        return await query_task(db, current_user, memory_job_id, chapter_id, stage_num)
    except MemoryChapterTaskNotFoundException as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post(
    "/jobs/{memoryJobId}/start",
    response_model=MemoryJob,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        404: {"model": DetailHTTPErrorResponse},
        409: {"model": DetailHTTPErrorResponse},
        503: {"model": DetailHTTPErrorResponse},
    },
)
async def start_memory_job(
    memory_job_id: Annotated[UUID, Path(alias="memoryJobId")],
    db: Annotated[AsyncSession, Depends(get_async_db)],
    current_user: Annotated[User, Depends(get_current_user)],
    dispatcher: Annotated[MemoryAgentDispatcher, Depends(get_dispatcher)],
) -> MemoryJob:
    try:
        return await start_job(db, current_user, dispatcher, memory_job_id)
    except MemoryJobNotFoundException as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except MemoryJobStateException as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except MemoryAgentEnqueueFailedException as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc


@router.post(
    "/jobs/{memoryJobId}/retry-failed",
    response_model=MemoryJob,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        404: {"model": DetailHTTPErrorResponse},
        409: {"model": DetailHTTPErrorResponse},
        503: {"model": DetailHTTPErrorResponse},
    },
)
async def retry_failed_memory_tasks(
    memory_job_id: Annotated[UUID, Path(alias="memoryJobId")],
    db: Annotated[AsyncSession, Depends(get_async_db)],
    current_user: Annotated[User, Depends(get_current_user)],
    dispatcher: Annotated[MemoryAgentDispatcher, Depends(get_dispatcher)],
) -> MemoryJob:
    try:
        return await retry_failed_tasks(db, current_user, dispatcher, memory_job_id)
    except MemoryJobNotFoundException as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except MemoryJobStateException as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except MemoryAgentEnqueueFailedException as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc


@router.post(
    "/jobs/{memoryJobId}/abort",
    response_model=MemoryJob,
    responses={404: {"model": DetailHTTPErrorResponse}},
)
async def abort_memory_job(
    memory_job_id: Annotated[UUID, Path(alias="memoryJobId")],
    db: Annotated[AsyncSession, Depends(get_async_db)],
    current_user: Annotated[User, Depends(get_current_user)],
) -> MemoryJob:
    try:
        return await abort_job(db, current_user, memory_job_id)
    except MemoryJobNotFoundException as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post(
    "/jobs/{memoryJobId}/tasks/{chapterId}/start",
    response_model=MemoryChapterTask,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        404: {"model": DetailHTTPErrorResponse},
        409: {"model": DetailHTTPErrorResponse},
        503: {"model": DetailHTTPErrorResponse},
    },
)
async def start_memory_task(
    memory_job_id: Annotated[UUID, Path(alias="memoryJobId")],
    chapter_id: Annotated[UUID, Path(alias="chapterId")],
    db: Annotated[AsyncSession, Depends(get_async_db)],
    current_user: Annotated[User, Depends(get_current_user)],
    dispatcher: Annotated[MemoryAgentDispatcher, Depends(get_dispatcher)],
    stage_num: Annotated[int, Query(alias="stageNum")] = 0,
) -> MemoryChapterTask:
    try:
        return await start_task(db, current_user, dispatcher, memory_job_id, chapter_id, stage_num)
    except MemoryChapterTaskNotFoundException as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except MemoryChapterTaskStateException as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except MemoryAgentEnqueueFailedException as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc


@router.post(
    "/jobs/{memoryJobId}/tasks/{chapterId}/retry",
    response_model=MemoryChapterTask,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        404: {"model": DetailHTTPErrorResponse},
        409: {"model": DetailHTTPErrorResponse},
        503: {"model": DetailHTTPErrorResponse},
    },
)
async def retry_memory_task(
    memory_job_id: Annotated[UUID, Path(alias="memoryJobId")],
    chapter_id: Annotated[UUID, Path(alias="chapterId")],
    db: Annotated[AsyncSession, Depends(get_async_db)],
    current_user: Annotated[User, Depends(get_current_user)],
    dispatcher: Annotated[MemoryAgentDispatcher, Depends(get_dispatcher)],
    stage_num: Annotated[int, Query(alias="stageNum")] = 0,
) -> MemoryChapterTask:
    try:
        return await retry_task(db, current_user, dispatcher, memory_job_id, chapter_id, stage_num)
    except MemoryChapterTaskNotFoundException as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except MemoryChapterTaskStateException as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except MemoryAgentEnqueueFailedException as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc


@router.delete(
    "/jobs/{memoryJobId}/tasks/{chapterId}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        404: {"model": DetailHTTPErrorResponse},
        409: {"model": DetailHTTPErrorResponse},
    },
)
async def remove_memory_task(
    memory_job_id: Annotated[UUID, Path(alias="memoryJobId")],
    chapter_id: Annotated[UUID, Path(alias="chapterId")],
    db: Annotated[AsyncSession, Depends(get_async_db)],
    current_user: Annotated[User, Depends(get_current_user)],
    stage_num: Annotated[int, Query(alias="stageNum")] = 0,
) -> Response:
    try:
        await delete_task(db, current_user, memory_job_id, chapter_id, stage_num)
    except MemoryChapterTaskNotFoundException as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except MemoryChapterTaskStateException as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/jobs/{memoryJobId}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        404: {"model": DetailHTTPErrorResponse},
        409: {"model": DetailHTTPErrorResponse},
    },
)
async def remove_memory_job(
    memory_job_id: Annotated[UUID, Path(alias="memoryJobId")],
    db: Annotated[AsyncSession, Depends(get_async_db)],
    current_user: Annotated[User, Depends(get_current_user)],
) -> Response:
    try:
        await delete_job(db, current_user, memory_job_id)
    except MemoryJobNotFoundException as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except MemoryJobStateException as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)
