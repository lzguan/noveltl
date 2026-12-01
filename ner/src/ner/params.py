from dataclasses import dataclass
from enum import IntEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

ModelName = Literal["cluener", "do_nothing"]
SingleChar = Annotated[str, Field(min_length=1, max_length=1)]


class SepPriority(IntEnum):
    HIGH = 1
    MED = 2
    LOW = 3


class NERModelParamsBase(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        extra="forbid",
    )


def _default_cluener_separators() -> dict[str, SepPriority]:
    return {
        "\n": SepPriority.HIGH,
        "。": SepPriority.MED,
        "！": SepPriority.MED,
        "？": SepPriority.MED,
        ".": SepPriority.MED,
        "!": SepPriority.MED,
        "?": SepPriority.MED,
        "，": SepPriority.LOW,
        "；": SepPriority.LOW,
        "：": SepPriority.LOW,
        ",": SepPriority.LOW,
        ";": SepPriority.LOW,
        ":": SepPriority.LOW,
    }


class CluenerParams(NERModelParamsBase):
    chunk_size: int = Field(default=500, gt=0, le=512)
    separators: dict[SingleChar, SepPriority] = Field(
        default_factory=_default_cluener_separators,
        json_schema_extra={"default": {k: int(v) for k, v in _default_cluener_separators().items()}},
    )
    force_chunk: bool = False


class DoNothingParams(NERModelParamsBase):
    pass


@dataclass(frozen=True)
class ModelSpec:
    name: ModelName
    label: str
    description: str
    params_model: type[NERModelParamsBase]


MODEL_SPECS: tuple[ModelSpec, ...] = (
    ModelSpec(
        name="cluener",
        label="CLUENER (Chinese RoBERTa)",
        description="Chinese named entity recognition using uer/roberta-base-finetuned-cluener2020-chinese.",
        params_model=CluenerParams,
    ),
    ModelSpec(
        name="do_nothing",
        label="Do Nothing",
        description="No-op model returning empty labels (useful for testing).",
        params_model=DoNothingParams,
    ),
)

MODEL_SPECS_BY_NAME: dict[ModelName, ModelSpec] = {spec.name: spec for spec in MODEL_SPECS}


def validate_model_params(model_name: ModelName, raw_params: dict[str, Any]) -> NERModelParamsBase:
    return MODEL_SPECS_BY_NAME[model_name].params_model.model_validate(raw_params)
