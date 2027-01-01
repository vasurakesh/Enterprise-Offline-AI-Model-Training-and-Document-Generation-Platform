"""Turns text into BM25 term weights. Qdrant adds the rarity of each term at search time."""

import re
import zlib
from collections import Counter
from functools import lru_cache

import snowballstemmer

K1, B = 1.2, 0.75
# Passages have a similar length by design, so a fixed average is enough.
AVERAGE_TERMS = 110

# Python's \w leaves out the vowel signs of Indic scripts and would cut Hindi words apart.
WORD = r"(?:[^\W_]|[\u0300-\u036f\u064b-\u065f\u0900-\u0dff])+"
_words = re.compile(WORD)
# Letter numbers, file numbers, part numbers: "MWA/ENG/2026/118", "12(3)/2020-Fin", "IS-456".
_codes = re.compile(r"(?=[\w/().-]*\d)[A-Za-z0-9]+(?:[/().-]+[A-Za-z0-9]+)+")
_hindi = re.compile(r"[\u0900-\u097f]")
STOPWORDS = frozenset(
    "a an and are as at be been by for from has have in is it its of on or that the this to was were which "
    "will with what when where who how do does did can could should would about into than then there these "
    "those we you your our i me my".split()
)


def code_key(code: str) -> str:
    """The same number written with other separators or case gives the same key."""
    return re.sub(r"[^a-z0-9]+", "", code.lower())


@lru_cache(maxsize=100_000)
def _stem(word: str) -> str:
    # A stemmer object is not safe to share between threads, and creating one is cheap.
    return snowballstemmer.stemmer("hindi" if _hindi.search(word) else "english").stemWord(word)


def terms(text: str) -> list[str]:
    text = text.lower()
    found = [_stem(word) for word in _words.findall(text) if word not in STOPWORDS]
    found += [f"#{code_key(match[0])}" for match in _codes.finditer(text)]
    return found


def _ids(counts: dict[str, float]) -> dict[int, float]:
    result: dict[int, float] = {}
    for term, value in counts.items():
        key = zlib.crc32(term.encode())
        result[key] = result.get(key, 0) + value
    return result


def passage_weights(text: str) -> dict[int, float]:
    counts = Counter(terms(text))
    length = sum(counts.values())
    scale = K1 * (1 - B + B * length / AVERAGE_TERMS)
    return _ids({term: round(count * (K1 + 1) / (count + scale), 4) for term, count in counts.items()})


def query_weights(text: str) -> dict[int, float]:
    return _ids(dict.fromkeys(terms(text), 1.0))
