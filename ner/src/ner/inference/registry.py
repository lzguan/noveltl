import logging
from collections.abc import Mapping, Sequence
from time import monotonic
from typing import Any, Protocol

from ner.exceptions import NerApiException
from ner.inference.interfaces import InferenceInput, InferenceOutput, NERModel, Tokenizer
from ner.inference.utils import chunk_text
from ner.params import CluenerParams, DoNothingParams, ModelName
from ner.schemas import NerLabel

CLUENER_HF_MODEL = "uer/roberta-base-finetuned-cluener2020-chinese"
CLUENER_HF_REVISION = "cddd8fc233e373855a8c0a7f4b7eb83acb686a2b"


class TokenizerType(Protocol):
    def tokenize(self, text: str) -> list[str]: ...


class PipelineType(Protocol):
    @property
    def tokenizer(self) -> TokenizerType: ...

    def __call__(self, inputs: list[str], *, batch_size: int = ...) -> list[list[dict[str, Any]]]: ...


class CluenerTokenizer(Tokenizer):
    def __init__(self, tokenizer: TokenizerType) -> None:
        self.tokenizer = tokenizer

    def tokenize(self, text: str) -> list[str]:
        return self.tokenizer.tokenize(text)

    def tokenize_words(self, text: str) -> list[tuple[str, int]]:
        return [(t, 1) for t in self.tokenize(text)]


class CluenerModel(NERModel[CluenerParams]):
    def __init__(self, pipeline: PipelineType) -> None:
        self.pipeline = pipeline
        self.model_name = CLUENER_HF_MODEL
        self.is_deterministic = True
        self.tokenizer = CluenerTokenizer(pipeline.tokenizer)

    def _align_label(self, text: str, raw: Mapping[str, Any], chunk_start: int) -> tuple[NerLabel | None, str | None]:
        raw_word = str(raw.get("word", ""))
        abs_start = int(raw["start"]) + chunk_start
        abs_end = int(raw["end"]) + chunk_start
        raw_score = float(raw["score"])
        entity_group_val = raw.get("entity_group")
        entity_group = str(entity_group_val) if entity_group_val is not None else None

        if abs_start < 0 or abs_end <= abs_start or abs_end > len(text):
            return None, f"Dropped out-of-bounds span {raw_word!r} at [{abs_start}, {abs_end})."

        cleaned_word = raw_word.replace("##", "").replace(" ", "")
        if not cleaned_word or "[UNK]" in cleaned_word:
            return None, f"Dropped unaligned token span {raw_word!r} at [{abs_start}, {abs_end})."

        trimmed_start = abs_start
        trimmed_end = abs_end
        while trimmed_start < trimmed_end and text[trimmed_start].isspace():
            trimmed_start += 1
        while trimmed_end > trimmed_start and text[trimmed_end - 1].isspace():
            trimmed_end -= 1
        if trimmed_end <= trimmed_start:
            return None, f"Dropped whitespace-only span {raw_word!r} at [{abs_start}, {abs_end})."

        span_text = text[trimmed_start:trimmed_end]
        if self.normalize(span_text.replace(" ", "")) != self.normalize(cleaned_word):
            return (
                None,
                f"Dropped misaligned span {raw_word!r} at [{trimmed_start}, {trimmed_end}) (text={span_text!r}).",
            )

        score = min(max(raw_score, 0.0), 1.0)
        return (
            NerLabel(
                word=span_text,
                start=trimmed_start,
                end=trimmed_end,
                score=score,
                entity_group=entity_group,
            ),
            None,
        )

    def predict(self, text: str, params: CluenerParams) -> InferenceOutput:
        return self.predict_batch([InferenceInput(text=text, params=params)])[0]

    def predict_batch(
        self,
        items: Sequence[InferenceInput[CluenerParams]],
        *,
        batch_size: int = 8,
    ) -> list[InferenceOutput]:
        outputs = [InferenceOutput() for _ in items]
        chunk_meta: list[tuple[int, int]] = []
        chunk_texts: list[str] = []

        for item_idx, item in enumerate(items):
            if not item.text:
                continue
            try:
                item_chunks = list(
                    chunk_text(
                        item.text,
                        item.params.separators,
                        self.tokenizer,
                        item.params.chunk_size,
                        force_chunk=item.params.force_chunk,
                    )
                )
            except NerApiException as exc:
                outputs[item_idx].error = str(exc) or exc.__class__.__name__
                continue
            for chunk_str, chunk_start in item_chunks:
                if not chunk_str:
                    continue
                chunk_meta.append((item_idx, chunk_start))
                chunk_texts.append(chunk_str)

        if not chunk_texts:
            return outputs

        # Sort chunks by descending length so similar-length sequences share padding batches.
        order = sorted(range(len(chunk_texts)), key=lambda idx: len(chunk_texts[idx]), reverse=True)
        sorted_chunks = [chunk_texts[idx] for idx in order]
        sorted_raw_batches = self.pipeline(sorted_chunks, batch_size=batch_size)

        raw_batches: list[list[dict[str, Any]]] = [[] for _ in chunk_texts]
        for sorted_pos, orig_idx in enumerate(order):
            raw_batches[orig_idx] = sorted_raw_batches[sorted_pos]

        last_ends = [0] * len(items)
        for (item_idx, chunk_start), raw_labels in zip(chunk_meta, raw_batches, strict=True):
            text = items[item_idx].text
            output = outputs[item_idx]
            sorted_raw = sorted(raw_labels, key=lambda raw: (int(raw["start"]), -int(raw["end"])))
            for raw in sorted_raw:
                aligned, warning = self._align_label(text, raw, chunk_start)
                if warning is not None:
                    output.warnings.append(warning)
                    continue
                if aligned is None:
                    continue
                if aligned.start < last_ends[item_idx]:
                    output.warnings.append(
                        f"Dropped overlapping span {aligned.word!r} at [{aligned.start}, {aligned.end})."
                    )
                    continue
                output.labels.append(aligned)
                last_ends[item_idx] = aligned.end

        return outputs

    def get_tokenizer(self) -> Tokenizer:
        return self.tokenizer

    def normalize(self, text: str) -> str:
        return text.lower()


class _NoOpTokenizer(Tokenizer):
    def tokenize(self, text: str) -> list[str]:
        return []

    def tokenize_words(self, text: str) -> list[tuple[str, int]]:
        return []


class DoNothingModel(NERModel[DoNothingParams]):
    def __init__(self) -> None:
        self.model_name = "do_nothing"
        self.is_deterministic = True
        self._tokenizer = _NoOpTokenizer()

    def predict(self, text: str, params: DoNothingParams) -> InferenceOutput:
        del text, params
        return InferenceOutput()

    def predict_batch(
        self,
        items: Sequence[InferenceInput[DoNothingParams]],
        *,
        batch_size: int = 8,
    ) -> list[InferenceOutput]:
        del batch_size
        return [InferenceOutput() for _ in items]

    def get_tokenizer(self) -> Tokenizer:
        return self._tokenizer

    def normalize(self, text: str) -> str:
        return text


class Cluener:
    def __init__(self) -> None:
        from transformers import pipeline

        self.pipeline = pipeline(
            "token-classification",
            model=CLUENER_HF_MODEL,
            revision=CLUENER_HF_REVISION,
            aggregation_strategy="simple",
        )
        if self.pipeline.tokenizer is None:
            raise ValueError("Failed to load model tokenizer")
        # pyrefly: ignore[bad-argument-type]
        self.model: NERModel[CluenerParams] = CluenerModel(self.pipeline)


logger = logging.getLogger(__name__)
model_cache: dict[ModelName, NERModel[Any]] = {}


def get_ner_model(model_name: ModelName) -> NERModel[Any]:
    if model_name in model_cache:
        return model_cache[model_name]
    started_at = monotonic()
    logger.info("Loading NER model model=%s", model_name)
    if model_name == "cluener":
        model: NERModel[Any] = Cluener().model
    elif model_name == "do_nothing":
        model = DoNothingModel()
    else:
        raise ValueError(f"Model {model_name} not found in registry.")
    model_cache[model_name] = model
    logger.info("Loaded NER model model=%s elapsed_s=%.2f", model_name, monotonic() - started_at)
    return model
