import pytest

from src.translations.text_patterns import (
    TEXT_PATTERN_PRESETS,
    InvalidTextPatternError,
    find_pattern_occurrences,
    find_preset_occurrences,
)


def test_find_pattern_occurrences_supports_literal_and_regex_with_line_previews() -> None:
    text = "First line has [literal].\r\nSecond line mentions Alice and alice.\n" + ("x" * 100) + "TARGET" + ("y" * 100)

    literal = find_pattern_occurrences(text, "[literal]", regex=False)
    assert len(literal) == 1
    assert literal[0].match == "[literal]"
    assert literal[0].line_num == 1
    assert literal[0].line_start == 15
    assert literal[0].line_preview == "First line has [literal]."
    assert text[literal[0].start : literal[0].end] == "[literal]"

    insensitive = find_pattern_occurrences(text, r"\balice\b", regex=True, case_sensitive=False)
    assert [(item.match, item.line_num) for item in insensitive] == [("Alice", 2), ("alice", 2)]

    capped = find_pattern_occurrences(text, r"\balice\b", regex=True, case_sensitive=False, max_matches=1)
    assert [item.match for item in capped] == ["Alice"]

    windowed = find_pattern_occurrences(text, "TARGET", preview_context=5)
    assert len(windowed) == 1
    assert windowed[0].line_num == 3
    assert windowed[0].line_preview == "…xxxxxTARGETyyyyy…"


def test_find_pattern_occurrences_rejects_empty_and_invalid_patterns() -> None:
    with pytest.raises(InvalidTextPatternError, match="must not be empty"):
        find_pattern_occurrences("hello", "")

    with pytest.raises(InvalidTextPatternError, match="Invalid regular expression"):
        find_pattern_occurrences("hello", "[unclosed", regex=True)

    with pytest.raises(InvalidTextPatternError, match="must not match empty strings"):
        find_pattern_occurrences("hello", "a*", regex=True)


def test_preset_patterns_detect_weird_translation_output_without_clean_prose_false_positives() -> None:
    assert set(TEXT_PATTERN_PRESETS.keys()) == {"cjk_leakage", "unparsed_tag", "replacement_char"}

    clean_prose = "“He stepped forward — slowly,” she whispered, checking whether 3 < 5 and 7 > 4."
    for preset in TEXT_PATTERN_PRESETS:
        assert find_preset_occurrences(clean_prose, preset) == []

    cjk_hits = find_preset_occurrences("He drew his sword (青云剑) and struck。", "cjk_leakage")
    assert [hit.match for hit in cjk_hits] == ["青云剑", "。"]

    tag_hits = find_preset_occurrences("<title>Chapter One\nBody with </title> and <br/> tag.", "unparsed_tag")
    assert [(hit.match, hit.line_num) for hit in tag_hits] == [
        ("<title>", 1),
        ("</title>", 2),
        ("<br/>", 2),
    ]

    repl_hits = find_preset_occurrences("Broken encoding \ufffd\ufffd here.", "replacement_char")
    assert [(hit.match, hit.start, hit.end) for hit in repl_hits] == [("\ufffd\ufffd", 16, 18)]
