"""Compares the facts of a rewritten text with the text it came from.

Style must not change what is said. Numbers, dates, document numbers and names can be compared exactly, so
a figure that was lost or made up is always found. A sentence that got another meaning is not.
"""

import re
from collections import Counter
from dataclasses import asdict, dataclass, field

from ai.documents.metadata import find_dates
from ai.retrieval.graph import find_codes, find_names

from .text import Part, parts_from_text, sentences, words

_number = re.compile(r"\d+(?:[.,]\d+)*")
_placeholder = re.compile(r"\[(?!\d+\])[^\[\]\n]{2,80}\]")
_label = re.compile(r"(?m)^[A-Z][A-Za-z. ]{1,30}:")
_WORDS = dict(
    zip(
        "one two three four five six seven eight nine ten eleven twelve".split(),
        map(str, range(1, 13)),
        strict=True,
    )
)


@dataclass
class FactCheck:
    missing: list[str] = field(default_factory=list)  # in the original, not in the result
    added: list[str] = field(default_factory=list)  # in the result, not in the original
    open: list[str] = field(default_factory=list)  # places left for a person to fill in

    def as_dict(self) -> dict:
        return asdict(self)


def _plain(number: str) -> str:
    return re.sub(r"\.0+$", "", number.replace(",", "")).lstrip("0") or "0"


def _take(text: str) -> tuple[dict[str, str], str]:
    """Facts as comparable key -> as written, and the text without them."""
    found = {}
    for start, end, day in reversed(find_dates(text)):
        found[day] = text[start:end]
        text = f"{text[:start]} \0 {text[end:]}"
    for code in find_codes(text):
        found[re.sub(r"[^a-z0-9]", "", code.lower())] = code
        text = text.replace(code, " \0 ")
    for match in _number.finditer(text):
        found.setdefault(_plain(match[0]), match[0])
    return found, text


def _text(parts: list[Part]) -> str:
    """Without the numbers of headings and list items, which style may change."""
    rows = [" | ".join(part.header) if part.kind == "table" else part.text for part in parts]
    return "\n".join(rows)


def compare_facts(original: str, result: list[Part], *, raw: str = "", allowed: str = "") -> FactCheck:
    """`raw` is the result as text, for its tables. `allowed` is other text that names may come from, such as
    the style rules."""
    written = f"{_text(result)}\n{_rows(raw)}"
    check = FactCheck(open=list(dict.fromkeys(_placeholder.findall(written))))
    written = _placeholder.sub(" ", written)
    before, _ = _take(original)
    after, _ = _take(written)
    spelled = {_WORDS[word.lower()] for word in words(original) if word.lower() in _WORDS}
    respelled = {_WORDS[word.lower()] for word in words(written) if word.lower() in _WORDS}
    # The numbers in front of list items are in the original text, but say nothing.
    markers = {_plain(match) for match in re.findall(r"(?m)^\s*(\d{1,2})[.)]\s", original)}
    # A date can lose its year, or be taken apart, and its pieces are still right.
    pieces = {_plain(piece) for key in before for piece in key.split("-")}
    check.missing = [
        text
        for key, text in before.items()
        if key not in after and key not in respelled and key not in markers
    ]
    check.added = [
        text for key, text in after.items() if key not in before and key not in spelled and key not in pieces
    ]
    known = Counter(word.lower() for word in words(f"{original}\n{allowed}"))
    # "Reference Number:" at the start of a line is a label, not a name.
    for name in find_names(_label.sub(" ", written)):
        if sum(word.lower() in known for word in words(name)) < len(words(name)) / 2:
            check.added.append(name)
    return check


def lost_sentences(original: str, text: str) -> list[str]:
    """The sentences of the original whose facts the text no longer has, for another attempt."""
    missing = compare_facts(original, parts_from_text(text), raw=text).missing
    rows = [sentence for line in original.split("\n") for sentence in sentences(line)]
    return [row for row in rows if any(item in row for item in missing)]


def _rows(raw: str) -> str:
    return "\n".join(line for line in raw.split("\n") if line.count("|") >= 2)
