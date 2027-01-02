import re
from bisect import bisect_right
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, Literal

type TextPatternPresetName = Literal["cjk_leakage", "unparsed_tag", "replacement_char"]


class InvalidTextPatternError(ValueError):
    pass


@dataclass(frozen=True)
class TextPatternPreset:
    name: TextPatternPresetName
    label: str
    pattern: str
    description: str
    case_sensitive: bool = True


@dataclass(frozen=True)
class PatternOccurrence:
    start: int
    end: int
    match: str
    line_num: int
    line_start: int
    line_preview: str


TEXT_PATTERN_PRESETS: Final[Mapping[TextPatternPresetName, TextPatternPreset]] = {
    "cjk_leakage": TextPatternPreset(
        name="cjk_leakage",
        label="CJK leakage",
        pattern=r"[\u3000-\u303f\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff\uff01-\uff60]+",
        description="Untranslated CJK ideographs, kana, hangul, or fullwidth punctuation",
    ),
    "unparsed_tag": TextPatternPreset(
        name="unparsed_tag",
        label="Unparsed tag",
        pattern=r"</?[a-zA-Z][a-zA-Z0-9_-]*(?:\s+[^<>\r\n]*)?/?>",
        description="Unparsed HTML/XML/prompt tags such as <title> or </title>",
    ),
    "replacement_char": TextPatternPreset(
        name="replacement_char",
        label="Replacement character",
        pattern=r"\ufffd+",
        description="Unicode replacement character (U+FFFD) indicating broken decoding",
    ),
}


def compile_text_pattern(pattern: str, *, regex: bool = False, case_sensitive: bool = True) -> re.Pattern[str]:
    if not pattern:
        raise InvalidTextPatternError("Pattern must not be empty")
    flags = 0 if case_sensitive else re.IGNORECASE
    if not regex:
        return re.compile(re.escape(pattern), flags)
    try:
        compiled = re.compile(pattern, flags)
    except re.error as exc:
        raise InvalidTextPatternError(f"Invalid regular expression: {exc}") from exc
    if compiled.search("") is not None:
        raise InvalidTextPatternError("Regular expression must not match empty strings")
    return compiled


def _line_starts(text: str) -> list[int]:
    starts = [0]
    offset = 0
    while True:
        newline = text.find("\n", offset)
        if newline == -1:
            break
        starts.append(newline + 1)
        offset = newline + 1
    return starts


def _build_line_preview(line: str, match_col_start: int, match_col_end: int, preview_context: int) -> str:
    if preview_context < 0:
        return line
    clamped_end = min(len(line), match_col_end)
    window_start = max(0, match_col_start - preview_context)
    window_end = min(len(line), clamped_end + preview_context)
    prefix = "…" if window_start > 0 else ""
    suffix = "…" if window_end < len(line) else ""
    return f"{prefix}{line[window_start:window_end]}{suffix}"


def find_pattern_occurrences(
    text: str,
    pattern: str,
    *,
    regex: bool = False,
    case_sensitive: bool = True,
    max_matches: int | None = None,
    preview_context: int = 80,
) -> list[PatternOccurrence]:
    compiled = compile_text_pattern(pattern, regex=regex, case_sensitive=case_sensitive)
    if not text or (max_matches is not None and max_matches <= 0):
        return []

    starts = _line_starts(text)
    occurrences: list[PatternOccurrence] = []
    for match in compiled.finditer(text):
        start, end = match.start(), match.end()
        if end == start:
            continue
        line_index = bisect_right(starts, start) - 1
        line_offset = starts[line_index]
        raw_line_end = starts[line_index + 1] - 1 if line_index + 1 < len(starts) else len(text)
        line = text[line_offset:raw_line_end].rstrip("\r")
        col_start = start - line_offset
        col_end = end - line_offset
        occurrences.append(
            PatternOccurrence(
                start=start,
                end=end,
                match=match.group(0),
                line_num=line_index + 1,
                line_start=col_start,
                line_preview=_build_line_preview(line, col_start, col_end, preview_context),
            )
        )
        if max_matches is not None and len(occurrences) >= max_matches:
            break
    return occurrences


def find_preset_occurrences(
    text: str,
    preset: TextPatternPresetName,
    *,
    max_matches: int | None = None,
    preview_context: int = 80,
) -> list[PatternOccurrence]:
    spec = TEXT_PATTERN_PRESETS[preset]
    return find_pattern_occurrences(
        text,
        spec.pattern,
        regex=True,
        case_sensitive=spec.case_sensitive,
        max_matches=max_matches,
        preview_context=preview_context,
    )
