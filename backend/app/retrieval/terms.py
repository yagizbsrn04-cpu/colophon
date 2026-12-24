"""Turns text into search terms, in 13 languages.

Every word is stored twice: as it is written and as its stem, both without accents. The first finds exact words and
words typed without accents, the second finds other forms of the word. Chinese and Japanese have no spaces, so there
every pair of neighbouring characters is a term.
"""

import unicodedata
from collections import Counter
from collections.abc import Iterable, Iterator
from functools import lru_cache
from threading import local
from typing import NamedTuple

import regex
import Stemmer

_CJK = r"\p{Han}\p{Hiragana}\p{Katakana}ー々"
_TOKEN = regex.compile(rf"(?P<cjk>[{_CJK}]+)|(?:(?![{_CJK}])[\p{{L}}\p{{M}}\p{{N}}])+")
# Accents of Latin, Greek and Cyrillic letters and Arabic vowel signs. Signs of other scripts are letters: Hindi vowels.
_ACCENTS = regex.compile(r"[\u0300-\u036f\u0640\u064b-\u065f\u0670]")
_PLAIN = str.maketrans({"ı": "i", "ł": "l", "ø": "o", "đ": "d", "æ": "ae", "œ": "oe", "ى": "ي", "ة": "ه"})  # noqa: RUF001
_STEMMERS = {
    "en": "english", "de": "german", "fr": "french", "es": "spanish", "ru": "russian",
    "tr": "turkish", "ar": "arabic", "hi": "hindi", "pl": "polish", "uk": "ukrainian",
}  # fmt: skip
# The first letters stand for the word: Bulgarian has no stemmer here, and the Turkish one misses common endings
# (it does not connect the words for "invoice" and "its invoice")
_CUT = {"bg": 6, "tr": 5}
_MAX_TERM = 64
_threads = local()


class Token(NamedTuple):
    start: int
    end: int
    text: str
    pair: bool


def tokens(text: str) -> Iterator[Token]:
    for m in _TOKEN.finditer(text):
        if m["cjk"] is None:
            yield Token(m.start(), m.end(), m[0], False)
        elif len(m[0]) == 1:
            yield Token(m.start(), m.end(), m[0], True)
        else:
            for i in range(m.start(), m.end() - 1):
                yield Token(i, i + 2, text[i : i + 2], True)


def fold(word: str) -> str:
    plain = _ACCENTS.sub("", unicodedata.normalize("NFKD", word.casefold()))
    return unicodedata.normalize("NFC", plain).translate(_PLAIN)[:_MAX_TERM]


def _stemmer(language: str) -> Stemmer.Stemmer:
    """A stemmer must not be shared between threads."""
    if not hasattr(_threads, "stemmers"):
        _threads.stemmers = {}
    if language not in _threads.stemmers:
        _threads.stemmers[language] = Stemmer.Stemmer(_STEMMERS[language])
    found: Stemmer.Stemmer = _threads.stemmers[language]
    return found


@lru_cache(100_000)
def word_terms(word: str, language: str | None) -> frozenset[str]:
    lower = (word.replace("I", "ı").replace("İ", "i") if language == "tr" else word).lower()  # noqa: RUF001
    surface = fold(lower)
    found = {surface}
    if language in _STEMMERS:
        found.add(fold(_stemmer(language).stemWord(lower)))
    if (cut := _CUT.get(language or "")) and len(surface) >= cut and not surface.isdigit():
        found.add(surface[:cut] + "*")  # the star keeps it apart from a real word of that length
    return frozenset(found - {""})


def index_terms(text: str, language: str | None) -> tuple[Counter[str], int]:
    """Terms with their counts, and the number of words."""
    counts: Counter[str] = Counter()
    length = 0
    for token in tokens(text):
        length += 1
        counts.update({fold(token.text)} if token.pair else word_terms(token.text, language))
    return counts, length


def query_groups(query: str, languages: Iterable[str | None]) -> list[frozenset[str]]:
    """One group for each different word of the query: any term of the group counts as that word."""
    scope = set(languages) | {None}
    groups: dict[str, frozenset[str]] = {}
    for token in tokens(query):
        key = fold(token.text)
        if key and key not in groups:
            groups[key] = (
                frozenset({key}) if token.pair else frozenset().union(*(word_terms(token.text, x) for x in scope))
            )
    return list(groups.values())[:40]


def marks(text: str, language: str | None, wanted: frozenset[str]) -> list[tuple[int, int]]:
    """Where the words of the query stand in the text."""
    found: list[tuple[int, int]] = []
    for token in tokens(text):
        if (fold(token.text) in wanted) if token.pair else not wanted.isdisjoint(word_terms(token.text, language)):
            if found and token.start <= found[-1][1]:
                found[-1] = (found[-1][0], token.end)
            else:
                found.append((token.start, token.end))
    return found
