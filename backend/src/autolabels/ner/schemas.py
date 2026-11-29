import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from src.autolabels.ner.exceptions import NerUnavailableReason
from src.schemas import Model

NerBatchStatus = Literal["queued", "running", "paused", "cancelled", "completed"]
NerTerminalItemStatus = Literal["done", "failed", "cancelled"]


class NerModelCatalogEntry(Model):
    name: str
    label: str
    description: str
    params_schema: dict[str, Any]


class NerModelsResponse(Model):
    models: list[NerModelCatalogEntry]


class NerCatalogAvailability(Model):
    available: bool
    reason: NerUnavailableReason | None = None
    models: list[NerModelCatalogEntry] = Field(default_factory=list)


class NerBatchItemPayload(Model):
    id: str = Field(min_length=1, max_length=256)
    model_name: str = Field(min_length=1, max_length=128)
    params: dict[str, Any] = Field(default_factory=dict)
    text: str


class NerCreateBatchResponse(Model):
    batch_id: uuid.UUID
    status: NerBatchStatus
    total: int


class NerBatchStatusResponse(Model):
    batch_id: uuid.UUID
    status: NerBatchStatus
    pending: int
    running: int
    done: int
    failed: int
    cancelled: int
    total: int
    created_at: datetime
    updated_at: datetime


class NerLabelItem(Model):
    word: str
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    score: float = Field(ge=0.0, le=1.0)
    entity_group: str | None = None


class NerItemResult(Model):
    seq: int = Field(ge=1)
    id: str
    status: NerTerminalItemStatus
    labels: list[NerLabelItem] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None
