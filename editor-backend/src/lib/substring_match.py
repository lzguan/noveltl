from collections.abc import Callable, Iterable


class SubstringMatcher[T]:
    """Stateful exact substring matcher over a set of pattern objects.

    Each pattern is indexed by the string returned from ``key`` and returned at most once
    across calls to ``pop_matches``.
    """

    def __init__(self, patterns: Iterable[T], *, key: Callable[[T], str]) -> None:
        self._key = key
        self._empty_patterns: list[T] = []
        self._single_char_buckets: dict[str, list[T]] = {}
        self._bigram_buckets: dict[str, list[T]] = {}
        for pattern in patterns:
            needle = key(pattern)
            if not needle:
                self._empty_patterns.append(pattern)
            elif len(needle) == 1:
                self._single_char_buckets.setdefault(needle, []).append(pattern)
            else:
                self._bigram_buckets.setdefault(needle[:2], []).append(pattern)

    @property
    def empty(self) -> bool:
        """Return whether no unmatched patterns remain."""
        return not self._empty_patterns and not self._single_char_buckets and not self._bigram_buckets

    def pop_matches(self, text: str) -> list[T]:
        """Remove and return all remaining patterns whose key occurs in ``text``.

        Order of returned patterns is unspecified. Empty-string keys match any ``text``.
        """
        matches: list[T] = []
        if self._empty_patterns:
            matches.extend(self._empty_patterns)
            self._empty_patterns.clear()
        if self._single_char_buckets and text:
            for ch in set(text) & self._single_char_buckets.keys():
                matches.extend(self._single_char_buckets.pop(ch))
        if self._bigram_buckets and len(text) >= 2:
            bigrams = {text[i : i + 2] for i in range(len(text) - 1)}
            for bg in bigrams & self._bigram_buckets.keys():
                bucket = self._bigram_buckets[bg]
                remaining: list[T] = []
                for pattern in bucket:
                    if self._key(pattern) in text:
                        matches.append(pattern)
                    else:
                        remaining.append(pattern)
                if remaining:
                    self._bigram_buckets[bg] = remaining
                else:
                    del self._bigram_buckets[bg]
        return matches
