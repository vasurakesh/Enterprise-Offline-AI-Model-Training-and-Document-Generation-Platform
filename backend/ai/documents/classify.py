"""Suggests a category from phrases that administrators can edit.

Rules are used instead of a language model because they work without one, give the same answer every
time, and can show why they chose a category. Anything with the same `classify` signature can replace them.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from .blocks import Block

OPENING_CHARACTERS = 1200
OPENING, HEADING, BODY = 3, 2, 1  # points for a phrase, by the most telling place it appears in
MIN_SCORE = 3


@dataclass
class Suggestion:
    category: str
    score: int
    confidence: float
    evidence: list[str] = field(default_factory=list)


def _pattern(phrase: str) -> re.Pattern:
    words = r"\s+".join(re.escape(word) for word in phrase.split())
    return re.compile(rf"(?<!\w){words}(?!\w)", re.IGNORECASE)


def classify(blocks: list[Block], filename: str, rules: Iterable[tuple[str, list[str]]]) -> Suggestion | None:
    """The best category, or None when nothing fits clearly."""
    body = "\n".join(block.text for block in blocks[:2000])
    opening = re.sub(r"[_\-.]+", " ", filename) + "\n" + body[:OPENING_CHARACTERS]
    headings = "\n".join(block.text for block in blocks if block.kind == "heading")
    ranking = []
    for category, phrases in rules:
        score, evidence = 0, []
        for phrase in filter(str.strip, phrases):
            pattern = _pattern(phrase)
            points = next(
                (
                    value
                    for value, text in ((OPENING, opening), (HEADING, headings), (BODY, body))
                    if pattern.search(text)
                ),
                0,
            )
            if points:
                score += points
                evidence.append(phrase)
        ranking.append((score, category, evidence))
    ranking.sort(key=lambda item: -item[0])
    if not ranking or ranking[0][0] < MIN_SCORE:
        return None
    score, category, evidence = ranking[0]
    second = ranking[1][0] if len(ranking) > 1 else 0
    if score == second:
        return None
    return Suggestion(category, score, round(score / (score + second) * min(1, score / 6), 2), evidence)
