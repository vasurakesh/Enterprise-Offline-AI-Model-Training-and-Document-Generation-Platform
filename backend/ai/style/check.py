"""Compares a text with style rules. The same measurements that made the rules are taken of the text."""

import re
from dataclasses import asdict, dataclass, field
from typing import Any

from ai.retrieval.graph import find_terms, normalize_title

from .measure import Measurement, heading_key, measure, short_forms
from .rules import KINDS, PARTS
from .terms import Term, TermIssue, check_terms
from .text import Part

PASSED, FAILED, OPEN = "passed", "failed", "open"  # open: the text says nothing about it
TOLERANCE = 0.1  # for lengths


@dataclass
class Finding:
    """What the check says about one rule. `index` is its place in the list that was checked."""

    index: int
    kind: str
    status: str
    detail: str = ""


@dataclass
class StyleCheck:
    findings: list[Finding]
    terms: list[TermIssue] = field(default_factory=list)
    words: int = 0
    sentences: int = 0

    @property
    def score(self) -> int | None:
        """How many of the rules that could be checked are followed, in percent."""
        good = sum(item.status == PASSED for item in self.findings)
        bad = sum(item.status == FAILED for item in self.findings) + bool(self.terms)
        return round(100 * good / (good + bad)) if good + bad else None

    def failed(self) -> list[Finding]:
        return [item for item in self.findings if item.status == FAILED]

    def as_dict(self) -> dict:
        return asdict(self) | {"score": self.score}


def _begins(text: str, starts: list[str]) -> bool:
    start = normalize_title(text)
    return any(start.startswith(normalize_title(item)) for item in starts)


def _ordered(items: list[str], found: list[str]) -> bool:
    places = [found.index(item) for item in items if item in found]
    return places == sorted(places)


def _list(names: list[str]) -> str:
    return ", ".join(f"“{name}”" for name in names)


def _check(kind: str, value: Any, found: Any, measured: Measurement, text: str) -> tuple[str, str]:
    spec = KINDS[kind]
    if kind == "abbreviations":
        known = dict(item.split(":", 1) for item in value if ":" in item)
        wrong = [
            f"{item.label} is {known[item.label].strip()}, not {item.meaning}"
            for item in find_terms(text)
            if item.label in known and normalize_title(known[item.label]) != normalize_title(item.meaning)
        ]
        if wrong:
            return FAILED, "; ".join(wrong)
        return (PASSED if any(re.search(rf"\b{re.escape(short)}\b", text) for short in known) else OPEN), ""
    if kind == "parts":
        missing = [PARTS[item] for item in value if item not in (found or [])]
        if missing:
            return FAILED, f"Missing: {', '.join(missing)}"
        return (PASSED, "") if _ordered(value, found) else (FAILED, "The parts are in another order")
    if kind == "sections":
        have = [heading_key(item) for item in found or []]
        missing = [item for item in value if heading_key(item) not in have]
        if missing:
            return FAILED, f"Missing: {_list(missing)}"
        keys = [heading_key(item) for item in value]
        return (PASSED, "") if _ordered(keys, have) else (FAILED, "The sections are in another order")
    if kind == "tables":
        return (PASSED, "") if found else (FAILED, "There is no table")
    if kind in ("salutation", "sign_off") and not found:
        return FAILED, "Missing"
    if found is None:
        return OPEN, ""
    if kind == "explain_abbreviations":
        names = short_forms(text) - {item.label for item in find_terms(text)}
        return (FAILED, f"Not explained: {', '.join(sorted(names)[:5])}") if names else (PASSED, "")
    if spec.input == "choice":
        if found == value:
            return PASSED, ""
        name = spec.options[found][0] if found in spec.options else found
        shown = measured.examples.get(kind, [])
        return FAILED, f"Here: {name}" + (f", such as “{shown[0].text[:120]}”" if shown else "")
    if spec.input == "range":
        low, high = value
        good = low * (1 - TOLERANCE) <= found <= high * (1 + TOLERANCE)
        return (PASSED, "") if good else (FAILED, f"Here: {round(found)}")
    if kind in ("salutation", "sign_off", "opening", "closing", "conclusion"):
        return (PASSED, "") if _begins(found[0], value) else (FAILED, f"Here: “{found[0][:120]}”")
    return OPEN, ""


def check_style(
    parts: list[Part], rules: list[tuple[str, Any]], terms: list[Term] = (), *, whole=True, measured=None
) -> StyleCheck:
    """`rules` are kinds with their values. `whole` says whether the text is a complete document: a paragraph
    needs no salutation."""
    measured = measured or measure(parts)
    text = "\n".join(part.text for part in parts)
    findings = []
    for index, (kind, value) in enumerate(rules):
        spec = KINDS[kind]
        status, detail = OPEN, ""
        if spec.checked and (whole or not spec.whole) and measured.words:
            status, detail = _check(kind, value, measured.values.get(kind), measured, text)
        findings.append(Finding(index, kind, status, detail))
    return StyleCheck(findings, check_terms(text, list(terms)), measured.words, measured.sentences)
