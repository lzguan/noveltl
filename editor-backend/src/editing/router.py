import uuid
from typing import Annotated

from fastapi import APIRouter, Body, Depends, HTTPException, Path, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.auth.dependencies import get_current_user
from src.auth.models import User
from src.database import get_async_db
from src.editing.schemas import EagerEntry, EditChapterData
from src.editing.service import query_edit_chapter_data, query_edit_chapter_data_only_label_data
from src.novels.exceptions import ChapterContentNotFoundException

router = APIRouter()


@router.post("/edit-chapter-data/{chapterId}", response_model=EditChapterData)
async def read_edit_chapter_data(
    chapter_id: Annotated[uuid.UUID, Path(alias="chapterId")],
    db: Annotated[AsyncSession, Depends(get_async_db)],
    current_user: Annotated[User, Depends(get_current_user)],
    eager: Annotated[
        list[uuid.UUID],
        Body(alias="eager", description="List of label group IDs for which to fetch eager label data"),
    ],
):
    try:
        return await query_edit_chapter_data(db, current_user, chapter_id, eager)
    except ChapterContentNotFoundException as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Chapter not found or insufficient permissions."
        ) from e


@router.post("/edit-chapter-data/{chapterId}/label-data", response_model=list[EagerEntry])
async def read_edit_chapter_label_data(
    chapter_id: Annotated[uuid.UUID, Path(alias="chapterId")],
    db: Annotated[AsyncSession, Depends(get_async_db)],
    current_user: Annotated[User, Depends(get_current_user)],
    label_group_ids: Annotated[
        list[uuid.UUID],
        Body(alias="labelGroupIds", description="Label group IDs to fetch label data and labels for"),
    ],
):
    try:
        return await query_edit_chapter_data_only_label_data(db, current_user, chapter_id, label_group_ids)
    except ChapterContentNotFoundException as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Chapter not found or insufficient permissions."
        ) from e
