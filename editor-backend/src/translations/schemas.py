import uuid
from datetime import datetime
from typing import Annotated, Any, Literal, Self

from pydantic import ConfigDict, Field, model_validator

from src.novels.constants import NovelType
from src.schemas import Model
from src.translations.actions.configs import (
    DEFAULT_MEMORY_FILTER_CATEGORIES as DEFAULT_MEMORY_FILTER_CATEGORIES,
)
from src.translations.actions.configs import (
    ConventionsInput as ConventionsInput,
)
from src.translations.actions.configs import (
    FilterMemoriesConfig as FilterMemoriesConfig,
)
from src.translations.actions.configs import (
    FilterMemoriesStageCreate as FilterMemoriesStageCreate,
)
from src.translations.actions.configs import (
    LoadInputsConfig as LoadInputsConfig,
)
from src.translations.actions.configs import (
    MemoriesInput as MemoriesInput,
)
from src.translations.actions.configs import (
    MemoryFilterCategory as MemoryFilterCategory,
)
from src.translations.actions.configs import (
    PruneMemoriesConfig as PruneMemoriesConfig,
)
from src.translations.actions.configs import (
    PruneMemoriesStageCreate as PruneMemoriesStageCreate,
)
from src.translations.actions.configs import (
    StageConfig as StageConfig,
)
from src.translations.actions.configs import (
    TermsInput as TermsInput,
)
from src.translations.actions.configs import (
    TranslateConfig as TranslateConfig,
)
from src.translations.actions.configs import (
    TranslateStageCreate as TranslateStageCreate,
)
from src.translations.actions.configs import (
    TranslationInput as TranslationInput,
)
from src.translations.actions.configs import (
    TranslationStageCreate as TranslationStageCreate,
)
from src.translations.actions.configs import (
    stage_config as stage_config,
)
from src.translations.types import (
    TranslationTaskStatus,
    infer_pipeline,
)

MAX_STAGES = 5


class TranslationActionMetadata(Model):
    name: str
    label: str
    config_schema: dict[str, Any]


class TranslationActionsRead(Model):
    actions: list[TranslationActionMetadata]


class TranslationJobConfig(Model):
    start_chapter_num: int | None = Field(default=None, ge=0)
    end_chapter_num: int | None = Field(default=None, ge=0)
    batch_size: int = Field(gt=0)

    @model_validator(mode="after")
    def validate_chapter_range(self) -> Self:
        if (
            self.start_chapter_num is not None
            and self.end_chapter_num is not None
            and self.start_chapter_num >= self.end_chapter_num
        ):
            raise ValueError("start_chapter_num must be less than end_chapter_num")
        return self


class TranslationStageRequest(Model):
    action: str
    config: dict[str, Any] = Field(default_factory=dict)


# A creation request that may still have no stages; the pipeline builder checks these as it goes.
class TranslationJobDraft(Model):
    novel_id: uuid.UUID
    config: TranslationJobConfig
    inputs: dict[str, TranslationInput] = Field(default_factory=dict)
    stages: list[TranslationStageRequest] = Field(default_factory=list, max_length=MAX_STAGES)

    @model_validator(mode="after")
    def validate_inputs(self) -> Self:
        LoadInputsConfig(inputs=self.inputs)
        return self


class TranslationJobCreateRequest(TranslationJobDraft):
    """Public envelope; action-specific validation happens before job creation."""

    stages: list[TranslationStageRequest] = Field(min_length=1, max_length=MAX_STAGES)


class TranslationJobCreate(Model):
    """Validated internal request used by job creation and persistence."""

    novel_id: uuid.UUID
    config: TranslationJobConfig
    inputs: dict[str, TranslationInput] = Field(default_factory=dict)
    stages: list[TranslationStageCreate] = Field(min_length=1, max_length=MAX_STAGES)

    def loader_config(self) -> LoadInputsConfig:
        return LoadInputsConfig(inputs=self.inputs)

    @model_validator(mode="after")
    def validate_pipeline(self) -> Self:
        # Stage numbers match the stored pipeline, where the loader is stage 0.
        infer_pipeline(
            [
                self.loader_config().signature(),
                *(stage.config.signature() for stage in self.stages),
            ]
        )
        return self


class TranslationJobCreated(Model):
    job_id: uuid.UUID


class TranslationControlResult(Model):
    affected_batch_ids: list[uuid.UUID] = Field(default_factory=list)
    dispatched_task_ids: list[uuid.UUID] = Field(default_factory=list)
    dispatch_failed_task_ids: list[uuid.UUID] = Field(default_factory=list)


class TranslationTaskRead(Model):
    model_config = ConfigDict(from_attributes=True)
    task_id: uuid.UUID
    stage_id: uuid.UUID
    batch_id: uuid.UUID
    status: TranslationTaskStatus
    failed_at: datetime | None
    error: str | None
    claim_expires_at: datetime | None
    request_file_id: uuid.UUID | None
    output_file_id: uuid.UUID | None
    staged_chapter_count: int | None = None


class TranslationStageRead(Model):
    model_config = ConfigDict(from_attributes=True)
    stage_id: uuid.UUID
    stage_num: int
    action: str
    config: dict[str, Any]
    staged_chapter_count: int | None = None


class TranslationBatchRead(Model):
    model_config = ConfigDict(from_attributes=True)
    batch_id: uuid.UUID
    batch_num: int


class TranslationJobRead(Model):
    job_id: uuid.UUID
    novel_id: uuid.UUID
    config: dict[str, Any]
    stages: list[TranslationStageRead]
    batches: list[TranslationBatchRead]
    tasks: list[TranslationTaskRead]


class TranslationProgress(Model):
    total_tasks: int = 0
    completed_tasks: int = 0
    total_batches: int = 0
    completed_batches: int = 0
    failed_batches: int = 0
    cancelled_batches: int = 0
    active_batches: int = 0
    startable_batches: int = 0
    resumable_batches: int = 0
    retryable_batches: int = 0


class TranslationJobSummary(Model):
    job_id: uuid.UUID
    config: dict[str, Any]
    stages: list[TranslationStageRead]
    progress: TranslationProgress
    chapter_count: int = 0


class TranslationJobPage(Model):
    items: list[TranslationJobSummary]
    total: int


class TranslationBatchDetail(TranslationBatchRead):
    tasks: list[TranslationTaskRead]
    chapter_count: int = 0


class TranslationBatchPage(Model):
    job: TranslationJobSummary
    items: list[TranslationBatchDetail]
    total: int
    observed_at: datetime


class TranslationTaskFailureErrorEntry(Model):
    source: str
    chapter_id: uuid.UUID | None = None
    chapter_num: int | None = None
    stream: str | None = None
    code: str | None = None
    error: str | None = None
    raw: str | None = None


class TranslationTaskFailureRead(Model):
    failure_id: uuid.UUID
    attempt_num: int
    created_at: datetime
    provider_batch_id: str | None = None
    error: str | None = None
    salvaged_chapter_nums: list[int] = Field(default_factory=list)
    errors: list[TranslationTaskFailureErrorEntry] = Field(default_factory=list)


class TranslationTaskFailuresRead(Model):
    task_id: uuid.UUID
    failures: list[TranslationTaskFailureRead]


class TranslationTargetNovel(Model):
    model_config = ConfigDict(from_attributes=True)
    novel_id: uuid.UUID
    novel_title: str
    language_code: str
    novel_type: NovelType


class TranslationStagedStage(Model):
    stage_id: uuid.UUID
    stage_num: int
    action: str
    staged_chapter_count: int


class TranslationOutputChapterSummary(Model):
    chapter_id: uuid.UUID
    chapter_num: int
    chapter_title: str
    translated_title: str | None = None
    batch_id: uuid.UUID
    batch_num: int
    staged_at: datetime
    accepted_novel_ids: list[uuid.UUID] = Field(default_factory=list)


type UnstagedBatchStatus = Literal["failed", "cancelled", "processing", "pending"]


class TranslationUnstagedChapter(Model):
    chapter_id: uuid.UUID
    chapter_num: int
    chapter_title: str


class TranslationUnstagedBatchSummary(Model):
    batch_id: uuid.UUID
    batch_num: int
    status: UnstagedBatchStatus
    task_id: uuid.UUID
    stage_num: int
    error: str | None = None
    chapters: list[TranslationUnstagedChapter]


# items should really belong within batches, but we flatten them out for frontend convenience.
class TranslationOutputsRead(Model):
    selected_stage_id: uuid.UUID
    stages: list[TranslationStagedStage] = Field(default_factory=list)
    items: list[TranslationOutputChapterSummary] = Field(default_factory=list)
    unstaged_batches: list[TranslationUnstagedBatchSummary] = Field(default_factory=list)
    target_novels: list[TranslationTargetNovel] = Field(default_factory=list)
    default_target_novel_id: uuid.UUID | None = None


class TranslationOutputChapterDetail(Model):
    stage_id: uuid.UUID
    stage_num: int
    chapter_id: uuid.UUID
    chapter_num: int
    chapter_title: str
    translated_title: str | None = None
    batch_id: uuid.UUID
    batch_num: int
    source_chapter_content_id: uuid.UUID
    source_text: str
    translated_text: str
    staged_at: datetime


class TranslationAcceptJobScope(Model):
    mode: Literal["job"]


class TranslationAcceptBatchScope(Model):
    mode: Literal["batch"]
    batch_id: uuid.UUID


class TranslationAcceptRangeScope(Model):
    mode: Literal["range"]
    start_chapter_num: int = Field(ge=0)
    end_chapter_num: int = Field(ge=0)

    @model_validator(mode="after")
    def validate_range(self) -> Self:
        if self.start_chapter_num > self.end_chapter_num:
            raise ValueError("start_chapter_num must be less than or equal to end_chapter_num")
        return self


type TranslationAcceptScope = Annotated[
    TranslationAcceptJobScope | TranslationAcceptBatchScope | TranslationAcceptRangeScope,
    Field(discriminator="mode"),
]


class TranslationAcceptRequest(Model):
    target_novel_id: uuid.UUID
    scope: TranslationAcceptScope
    stage_id: uuid.UUID
    on_existing: Literal["skip", "overwrite"] = "skip"


class TranslationAcceptResult(Model):
    target_novel_id: uuid.UUID
    created_chapters: int
    updated_chapters: int
    skipped_chapters: int
    chapter_nums: list[int]
