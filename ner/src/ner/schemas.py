import uuid
from datetime import datetime
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.alias_generators import to_camel

from ner.params import ModelName, validate_model_params

BatchControlState = Literal["active", "paused", "cancelled"]
BatchStatus = Literal["queued", "running", "paused", "cancelled", "completed"]
ItemStatus = Literal["pending", "running", "done", "failed"]
TerminalItemStatus = Literal["done", "failed", "cancelled"]


class Model(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class HealthResponse(Model):
    ok: bool = True


class ModelCatalogEntry(Model):
    name: ModelName
    label: str
    description: str
    params_schema: dict[str, Any]


class ModelsResponse(Model):
    models: list[ModelCatalogEntry]


class NerBatchItemInput(Model):
    id: str = Field(min_length=1, max_length=256)
    model_name: ModelName
    params: dict[str, Any] = Field(default_factory=dict)
    text: str

    @model_validator(mode="after")
    def _validate_params(self) -> Self:
        validated = validate_model_params(self.model_name, self.params)
        self.params = validated.model_dump(by_alias=True, mode="json")
        return self


class CreateBatchResponse(Model):
    batch_id: uuid.UUID
    status: BatchStatus
    total: int


class BatchStatusResponse(Model):
    batch_id: uuid.UUID
    status: BatchStatus
    pending: int
    running: int
    done: int
    failed: int
    cancelled: int
    total: int
    created_at: datetime
    updated_at: datetime


class NerLabel(Model):
    word: str
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    score: float = Field(ge=0.0, le=1.0)
    entity_group: str | None = None


class NerItemResult(Model):
    seq: int = Field(ge=1)
    id: str
    status: TerminalItemStatus
    labels: list[NerLabel] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None
