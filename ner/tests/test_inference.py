from typing import Any

import pytest

from ner.exceptions import ChunkTooLargeException, TokenDoesNotExistException
from ner.inference.interfaces import InferenceInput, Tokenizer
from ner.inference.registry import CluenerModel, DoNothingModel
from ner.inference.utils import _chunk_blocks, chunk_text
from ner.params import CluenerParams, DoNothingParams, SepPriority, validate_model_params


class _CharTokenizer(Tokenizer):
    def tokenize(self, text: str) -> list[str]:
        return list(text)

    def tokenize_words(self, text: str) -> list[tuple[str, int]]:
        return [(ch, 1) for ch in text]


class _WordTokenizer(Tokenizer):
    def tokenize(self, text: str) -> list[str]:
        return text.strip().split(" ")

    def tokenize_words(self, text: str) -> list[tuple[str, int]]:
        return [(word, 1) for word in self.tokenize(text)]


class _MissingTokenTokenizer(Tokenizer):
    def tokenize(self, text: str) -> list[str]:
        return []

    def tokenize_words(self, text: str) -> list[tuple[str, int]]:
        return [("NOT_IN_TEXT", 2)]


class _FakeCharTokenizer:
    def tokenize(self, text: str) -> list[str]:
        return list(text)


class _FakeHFPipeline:
    def __init__(self, responses: dict[str, list[dict[str, Any]]]) -> None:
        self.tokenizer = _FakeCharTokenizer()
        self.responses = responses
        self.calls: list[tuple[list[str], int]] = []

    def __call__(self, inputs: list[str], *, batch_size: int = 8) -> list[list[dict[str, Any]]]:
        self.calls.append((list(inputs), batch_size))
        return [self.responses.get(chunk, []) for chunk in inputs]


class TestChunkUtils:
    def test_chunk_blocks_splits_with_priorities(self) -> None:
        separators = {".": SepPriority.HIGH, ",": SepPriority.MED, " ": SepPriority.LOW}
        chunks = list(_chunk_blocks("Hello, world. Done", separators))
        assert chunks == [
            ("Hello,", 0, SepPriority.MED),
            (" ", 6, SepPriority.LOW),
            ("world.", 7, SepPriority.HIGH),
            (" ", 13, SepPriority.LOW),
            ("Done", 14, None),
        ]

    def test_chunk_text_prefers_higher_priority_separator(self) -> None:
        separators = {"\n": SepPriority.HIGH, ",": SepPriority.LOW}
        text = "aaa,bbb\nccc,ddd"
        chunks = list(chunk_text(text, separators, _CharTokenizer(), max_chunk_size=10))
        assert chunks == [("aaa,bbb\n", 0), ("ccc,ddd", 8)]

    def test_chunk_text_raises_when_too_large_without_force(self) -> None:
        with pytest.raises(ChunkTooLargeException):
            list(chunk_text("abcdefghij", {"\n": SepPriority.HIGH}, _CharTokenizer(), max_chunk_size=4))

    def test_chunk_text_force_chunks_and_raises_on_missing_token(self) -> None:
        chunks = list(
            chunk_text(
                "one two three four five",
                {"\n": SepPriority.HIGH},
                _WordTokenizer(),
                max_chunk_size=2,
                force_chunk=True,
            )
        )
        assert chunks == [("one two", 0), (" three four", 7), (" five", 18)]

        with pytest.raises(TokenDoesNotExistException):
            list(
                chunk_text(
                    "abc",
                    {"\n": SepPriority.HIGH},
                    _MissingTokenTokenizer(),
                    max_chunk_size=1,
                    force_chunk=True,
                )
            )

    def test_chunk_text_empty_string_yields_nothing(self) -> None:
        assert list(chunk_text("", {"\n": SepPriority.HIGH}, _CharTokenizer(), max_chunk_size=10)) == []


class TestCluenerModel:
    def test_predict_batch_mixes_per_item_params_and_sorts_chunks_by_length(self) -> None:
        short_chunk = "林安"
        long_chunk = "青石城是个大地方。"
        second_chunk = "张无忌。"
        pipeline = _FakeHFPipeline(
            {
                short_chunk: [{"word": "林安", "start": 0, "end": 2, "score": 0.99, "entity_group": "name"}],
                long_chunk: [{"word": "青石城", "start": 0, "end": 3, "score": 0.95, "entity_group": "address"}],
                second_chunk: [{"word": "张无忌", "start": 0, "end": 3, "score": 0.92, "entity_group": "name"}],
            }
        )
        model = CluenerModel(pipeline)

        items = [
            InferenceInput(
                text=short_chunk,
                params=CluenerParams(chunk_size=5, separators={"。": SepPriority.HIGH}),
            ),
            InferenceInput(
                text=f"{long_chunk}{second_chunk}",
                params=CluenerParams(chunk_size=10, separators={"。": SepPriority.HIGH}),
            ),
        ]
        outputs = model.predict_batch(items, batch_size=4)

        # Single batched pipeline call with chunks sorted by descending length.
        assert len(pipeline.calls) == 1
        called_chunks, called_batch_size = pipeline.calls[0]
        assert called_batch_size == 4
        assert called_chunks == [long_chunk, second_chunk, short_chunk]

        # Results mapped back to original item positions and absolute offsets.
        assert outputs[0].error is None
        assert [(lbl.word, lbl.start, lbl.end, lbl.entity_group) for lbl in outputs[0].labels] == [
            ("林安", 0, 2, "name")
        ]
        assert outputs[1].error is None
        assert [(lbl.word, lbl.start, lbl.end, lbl.entity_group) for lbl in outputs[1].labels] == [
            ("青石城", 0, 3, "address"),
            ("张无忌", len(long_chunk), len(long_chunk) + 3, "name"),
        ]

    def test_predict_batch_isolates_per_item_chunking_errors(self) -> None:
        ok_text = "林安"
        pipeline = _FakeHFPipeline(
            {ok_text: [{"word": "林安", "start": 0, "end": 2, "score": 0.9, "entity_group": "name"}]}
        )
        model = CluenerModel(pipeline)

        outputs = model.predict_batch(
            [
                InferenceInput(
                    text="this sentence has no separator and exceeds limit",
                    params=CluenerParams(chunk_size=4, separators={"\n": SepPriority.HIGH}, force_chunk=False),
                ),
                InferenceInput(text=ok_text, params=CluenerParams(chunk_size=10)),
            ]
        )

        assert outputs[0].error == "ChunkTooLargeException"
        assert outputs[0].labels == []
        assert outputs[1].error is None
        assert [lbl.word for lbl in outputs[1].labels] == ["林安"]

    def test_align_label_trims_clamps_and_drops_bad_or_overlapping_spans(self) -> None:
        text = " Alice  met Bob "
        pipeline = _FakeHFPipeline(
            {
                text: [
                    # Trimmed whitespace + case-insensitive match + clamped score > 1.0
                    {"word": "alice", "start": 0, "end": 7, "score": 1.2, "entity_group": "name"},
                    # Overlapping with Alice -> dropped with warning
                    {"word": "lice", "start": 2, "end": 6, "score": 0.8, "entity_group": "name"},
                    # Out of bounds -> dropped
                    {"word": "oob", "start": 0, "end": 99, "score": 0.9, "entity_group": "name"},
                    # [UNK] -> dropped
                    {"word": "[UNK]", "start": 8, "end": 11, "score": 0.5, "entity_group": "name"},
                    # Misaligned -> dropped
                    {"word": "charlie", "start": 12, "end": 15, "score": 0.7, "entity_group": "name"},
                    # Valid second entity
                    {"word": "##bob", "start": 12, "end": 15, "score": 0.85, "entity_group": "name"},
                ]
            }
        )
        model = CluenerModel(pipeline)
        output = model.predict(text, CluenerParams(chunk_size=50))

        assert output.error is None
        assert [(lbl.word, lbl.start, lbl.end, lbl.score) for lbl in output.labels] == [
            ("Alice", 1, 6, 1.0),
            ("Bob", 12, 15, 0.85),
        ]
        assert len(output.warnings) == 4


def test_do_nothing_model() -> None:
    model = DoNothingModel()
    single = model.predict("林安来到青石城。", DoNothingParams())
    assert single.labels == []
    assert single.warnings == []
    assert single.error is None

    batch = model.predict_batch(
        [
            InferenceInput(text="a", params=DoNothingParams()),
            InferenceInput(text="b", params=DoNothingParams()),
        ]
    )
    assert len(batch) == 2
    assert all(out.labels == [] and out.error is None for out in batch)


def test_cluener_params_clamps_chunk_size_to_510() -> None:
    from pydantic import ValidationError

    params = validate_model_params("cluener", {"chunk_size": 510})
    assert isinstance(params, CluenerParams) and params.chunk_size == 510
    with pytest.raises(ValidationError):
        validate_model_params("cluener", {"chunk_size": 511})
