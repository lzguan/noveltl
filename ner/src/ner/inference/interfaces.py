from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol, TypeVar

from ner.params import NERModelParamsBase
from ner.schemas import NerLabel

P_contra = TypeVar("P_contra", contravariant=True, bound=NERModelParamsBase)


class Tokenizer(Protocol):
    def tokenize(self, text: str) -> list[str]: ...

    def tokenize_words(self, text: str) -> list[tuple[str, int]]: ...


@dataclass(frozen=True)
class InferenceInput[P: NERModelParamsBase]:
    text: str
    params: P


@dataclass
class InferenceOutput:
    labels: list[NerLabel] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    error: str | None = None


class NERModel(Protocol[P_contra]):
    model_name: str
    is_deterministic: bool

    def predict(self, text: str, params: P_contra) -> InferenceOutput: ...

    def predict_batch(
        self,
        items: Sequence[InferenceInput[P_contra]],
        *,
        batch_size: int = 8,
    ) -> list[InferenceOutput]: ...

    def get_tokenizer(self) -> Tokenizer: ...

    def normalize(self, text: str) -> str: ...
