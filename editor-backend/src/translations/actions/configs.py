import uuid
from collections.abc import Mapping
from enum import StrEnum
from typing import Annotated, Any, ClassVar, Literal, Self

from pydantic import ConfigDict, Field, TypeAdapter, model_validator

from src.memory.types import MemoryType, PluginName, ReviewStatus
from src.schemas import Model
from src.translations.types import ActionName, ActionSignature, ModelName, StreamType

DEFAULT_TRANSLATION_MODEL: ModelName = "qwen-flash"


class MemoryFilterCategory(StrEnum):
    GENDER = "gender"
    ALIASES = "aliases"
    RELATIONS = "relations"
    DEFINITIONS = "definitions"
    CULTIVATION = "cultivation"
    APPEARANCE = "appearance"
    CHARACTER_FACTS = "character_facts"
    UNMARKED = "unmarked"


DEFAULT_MEMORY_FILTER_CATEGORIES: tuple[MemoryFilterCategory, ...] = (
    MemoryFilterCategory.GENDER,
    MemoryFilterCategory.ALIASES,
    MemoryFilterCategory.RELATIONS,
    MemoryFilterCategory.CULTIVATION,
    MemoryFilterCategory.UNMARKED,
)


class FilterMemoriesConfig(Model):
    model_config = ConfigDict(extra="forbid")

    max_summaries: int | None = Field(default=1, ge=0)
    categories: list[MemoryFilterCategory] | None = Field(
        default_factory=lambda: list(DEFAULT_MEMORY_FILTER_CATEGORIES)
    )
    only_mentioned_terms: bool = True
    expand_aliases: bool = True
    require_all_relation_terms: bool = True
    review_statuses: list[ReviewStatus] | None = None
    event_lookback_chapters: int | None = Field(default=3, ge=1)

    SIGNATURE: ClassVar[ActionSignature] = ActionSignature(
        inputs={"chapter": "chapter", "memories": "memories"},
        outputs={"memories": "memories"},
    )

    def signature(self) -> ActionSignature:
        return self.SIGNATURE


class FilterMemoriesStageCreate(Model):
    action: Literal["filter_memories"]
    config: FilterMemoriesConfig


class PruneMemoriesConfig(Model):
    model_config = ConfigDict(extra="forbid")

    model: ModelName = DEFAULT_TRANSLATION_MODEL
    instructions: str = ""
    temperature: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    max_output_tokens: int | None = Field(default=None, gt=0)

    SIGNATURE: ClassVar[ActionSignature] = ActionSignature(
        inputs={"chapter": "chapter", "memories": "memories"},
        outputs={"memories": "memories"},
    )

    def signature(self) -> ActionSignature:
        return self.SIGNATURE


class PruneMemoriesStageCreate(Model):
    action: Literal["prune_memories"]
    config: PruneMemoriesConfig


class TranslateConfig(Model):
    model_config = ConfigDict(extra="forbid")

    model: ModelName = DEFAULT_TRANSLATION_MODEL
    target_language: str = Field(default="English", min_length=1)
    instructions: str = ""
    temperature: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    max_output_tokens: int | None = Field(default=None, gt=0)
    presence_penalty: float | None = Field(default=None, ge=-2.0, le=2.0, allow_inf_nan=False)

    SIGNATURE: ClassVar[ActionSignature] = ActionSignature(
        inputs={"chapter": "chapter"},
        optional_inputs={"memories": "memories", "terms": "terms", "conventions": "conventions"},
        outputs={"chapter": "chapter"},
    )

    def signature(self) -> ActionSignature:
        return self.SIGNATURE


class TranslateStageCreate(Model):
    action: Literal["translate"]
    config: TranslateConfig


type TranslationStageCreate = Annotated[
    FilterMemoriesStageCreate | PruneMemoriesStageCreate | TranslateStageCreate,
    Field(discriminator="action"),
]


class MemoriesInput(Model):
    model_config = ConfigDict(extra="forbid")

    type: Literal["memories"]
    memory_group_id: uuid.UUID
    plugin_names: list[PluginName] | None = None
    memory_types: list[MemoryType] | None = None
    exclude_current_chapter: bool = True


class TermsInput(Model):
    model_config = ConfigDict(extra="forbid")

    type: Literal["terms"]
    memory_group_id: uuid.UUID


class ConventionsInput(Model):
    model_config = ConfigDict(extra="forbid")

    type: Literal["conventions"]
    memory_group_id: uuid.UUID


type TranslationInput = Annotated[MemoriesInput | TermsInput | ConventionsInput, Field(discriminator="type")]


class LoadInputsConfig(Model):
    model_config = ConfigDict(extra="forbid")

    inputs: dict[str, TranslationInput] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_inputs(self) -> Self:
        # Stages bind streams by name, and each stream is named after its type for now.
        for name, source in self.inputs.items():
            if name != source.type:
                raise ValueError(f"Input stream {name!r} must be named {source.type!r}")
        return self

    def signature(self) -> ActionSignature:
        outputs: dict[str, StreamType] = {"chapter": "chapter"}
        outputs.update({name: source.type for name, source in self.inputs.items()})
        return ActionSignature(inputs={}, outputs=outputs)


type StageConfig = LoadInputsConfig | FilterMemoriesConfig | PruneMemoriesConfig | TranslateConfig

_action_name = TypeAdapter(ActionName)


def stage_config(action: str, config: Mapping[str, Any]) -> StageConfig:
    match _action_name.validate_python(action):
        case "load_inputs":
            return LoadInputsConfig.model_validate(config)
        case "filter_memories":
            return FilterMemoriesConfig.model_validate(config)
        case "prune_memories":
            return PruneMemoriesConfig.model_validate(config)
        case "translate":
            return TranslateConfig.model_validate(config)
