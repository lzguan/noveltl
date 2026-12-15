"""
Permissions for AutoLabels. These are used to check if a user has permission to perform certain actions on auto labels, such as creating, modifying, or deleting them. The permissions are based on the user's role and their access to the associated label group and novel data.
"""

from typing import Any

from sqlalchemy import Select, exists, select

from src.auth.models import User
from src.autolabels.models import AutoLabel
from src.novels import models as novel_models
from src.novels.permissions import chapter_content_mod_access_select


def auto_label_mod_access_select[T: Select[*tuple[Any, ...]]](
    q: T,
    current_user: User,
    aliased_type: type[AutoLabel] = AutoLabel,
    *,
    edit_only: bool = False,
) -> T:
    subq = (
        select(1)
        .where(aliased_type.chapter_content_id == novel_models.ChapterContent.chapter_content_id)
        .correlate(aliased_type)
    )
    subq = chapter_content_mod_access_select(subq, current_user, edit_only=edit_only)
    return q.where(exists(subq))


def auto_label_mod_access_insert[T: Select[*tuple[Any, ...]]](
    stmt: T,
    current_user: User,
    *,
    edit_only: bool = False,
) -> T:
    return chapter_content_mod_access_select(stmt, current_user, edit_only=edit_only)
