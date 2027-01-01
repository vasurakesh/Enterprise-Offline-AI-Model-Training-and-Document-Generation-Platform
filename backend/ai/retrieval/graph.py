"""Finds what connects documents: references to other documents, and the names and terms they share.

Rules are used instead of a language model. They read a document in milliseconds, give the same result
each time, and point to the sentence behind every connection. Their limit is that they only see what is
written in a recognizable form.
"""

import re
from collections import Counter
from dataclasses import dataclass

from .keywords import code_key
from .passages import SENTENCE_END

SUPERSEDES, SUPERSEDED_BY, AMENDS, REFERENCES = "supersedes", "superseded_by", "amends", "references"

_sentences = re.compile(SENTENCE_END + r"\s+(?=[A-Z0-9(\"“\u0900-\u097f])|;\s+|\n+")
# A number with letters and at least two separators, or any number that words such as "letter No." introduce.
_code = re.compile(
    r"(?<![\w/.-])(?=[\w().-]*[/-])(?=[\w/().-]*\d)[A-Za-z0-9]+(?:\([\w]+\))?(?:[/.-]+[\w()]+)+"
)
_introduced = re.compile(
    r"\b(?:no|number|ref|reference|vide|letter|memorandum|o\.?m|order|circular|file)\b[\s.:#-]*(?:no\b\.?)?[\s:]*$",
    re.IGNORECASE,
)
_dates = re.compile(r"^\d{1,4}[/.-]\d{1,2}[/.-]\d{1,4}$")
_units = re.compile(r"^\d+[-.]\d+$|^\d+-[a-z]+$|^[a-z]+-\d+$|^\d+/\d+$", re.IGNORECASE)
_passive = re.compile(r"\b(?:superseded|replaced|cancelled|repealed)\s+by\b", re.IGNORECASE)
_replaces = re.compile(
    r"\b(?:in\s+super[sc]ession\s+of|supersed(?:es?|ing)|replac(?:es|ing)|cancels|repeals)\b", re.IGNORECASE
)
_changes = re.compile(r"\b(?:amends|amending|(?:amendment|corrigendum|addendum)\s+to)\b", re.IGNORECASE)


@dataclass(frozen=True)
class Link:
    """A mention of another document. `key` identifies its number. Without a number, `text` holds the words
    after the cue, which may contain the other document's title."""

    kind: str
    text: str
    key: str
    sentence: str


def normalize_title(title: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", title.lower()))


def find_codes(text: str) -> list[str]:
    """Document numbers in the text, as written."""
    found = []
    for match in _code.finditer(text):
        code = (
            match[0].rstrip(".-()/") if match[0].count("(") != match[0].count(")") else match[0].rstrip(".-/")
        )
        if _dates.match(code) or not any(char.isdigit() for char in code):
            continue
        introduced = _introduced.search(text[max(0, match.start() - 40) : match.start()])
        separators = len(re.findall(r"[/.-]+", code))
        strong = separators >= 2 and re.search(r"[A-Za-z]", code) and not _units.match(code)
        if (strong or introduced) and len(code_key(code)) >= 4:
            found.append(code)
    return list(dict.fromkeys(found))


def find_links(text: str, own_reference: str = "") -> list[Link]:
    links, own = [], code_key(own_reference)
    for sentence in _sentences.split(text):
        cue, kind = None, REFERENCES
        for pattern, value in ((_passive, SUPERSEDED_BY), (_replaces, SUPERSEDES), (_changes, AMENDS)):
            if cue := pattern.search(sentence):
                kind = value
                break
        codes = [code for code in find_codes(sentence) if code_key(code) != own]
        short = " ".join(sentence.split())[:400]
        # Only what follows the cue is replaced: "With reference to A, this cancels B".
        for code in codes:
            after = cue is not None and sentence.find(code) > cue.start()
            links.append(Link(kind if after else REFERENCES, code[:120], code_key(code)[:120], short))
        if cue and not any(sentence.find(code) > cue.start() for code in codes):
            following = " ".join(sentence[cue.end() :].split())[:200]
            if len(following.split()) >= 2:
                links.append(Link(kind, following, "", short))
    return list({(link.kind, link.key, link.text): link for link in links}.values())


# ------------------------------------------------------------------ names and terms

_abbreviation = re.compile(r"\(([A-Z][A-Za-z&.-]{1,9})\)")
_word = r"(?:[A-Z][a-z'’-]+|[A-Z]{2,6})"
_name = re.compile(rf"\b{_word}(?:\s+(?:(?:of\s+the|of|and|&)\s+)?{_word}){{1,5}}\b")
_SMALL = {"of", "the", "and", "for", "in", "to"}
_LEADING = {
    "The", "This", "That", "These", "Those", "A", "An", "In", "On", "At", "For", "To", "From", "By", "With",
    "All", "Any", "Each", "If", "As", "Our", "Your", "Dear", "Note", "No", "Ref", "Subject", "Date", "Dated",
    "Sheet", "Table", "Figure", "Page", "When", "While", "After", "Before", "Such", "Under", "See", "Item",
}  # fmt: skip
_CALENDAR = set(
    "January February March April May June July August September October November December "
    "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()
)


@dataclass(frozen=True)
class Entity:
    kind: str  # term (an abbreviation with its meaning) or name
    key: str
    label: str
    meaning: str = ""


def _expansion(before: str, short: str) -> str:
    """The words in front of "(SOR)" whose initials spell it: "Statement of Requirements"."""
    letters = [char.lower() for char in short if char.isalpha()]
    words = re.findall(r"[\w'’&-]+", before)[-len(letters) * 2 - 2 :]
    for start in range(len(words)):
        part = words[start:]
        if part[0].lower() in _SMALL:
            continue
        initials = [word[0].lower() for word in part if word.lower() not in _SMALL]
        every = [word[0].lower() for word in part]
        if letters in (initials, every) and len(part) > 1:
            return " ".join(part)
    return ""


def find_terms(text: str) -> list[Entity]:
    """Abbreviations the document explains itself."""
    found = {}
    for match in _abbreviation.finditer(text):
        short = match[1].strip(".")
        # A plural such as "SORs" stands for the same term.
        short = short[:-1] if len(short) > 2 and short[-1] == "s" and short[:-1].isupper() else short
        meaning = _expansion(text[max(0, match.start() - 150) : match.start()], short)
        if meaning:
            found[short.lower()] = Entity("term", short.lower(), short, meaning)
    return list(found.values())


def find_names(text: str) -> Counter:
    """Names of two or more capitalized words, such as "Lakeside Pumping Station", with their counts."""
    found: Counter = Counter()
    for line in text.split("\n"):
        letters = [char for char in line if char.isalpha()]
        if not letters or sum(char.isupper() for char in letters) > 0.6 * len(letters):
            continue  # a title in capitals, where every word would look like a name
        words = [word for word in line.split() if word[:1].isalpha()]
        if len(words) > 3 and sum(word[0].isupper() for word in words) >= 0.9 * len(words):
            continue
        for match in _name.finditer(line):
            parts = match[0].split()
            while parts and (parts[0] in _LEADING or parts[0].lower() in ("of", "and", "for", "the", "&")):
                parts.pop(0)
            if len(parts) < 2 or any(part in _CALENDAR for part in parts):
                continue
            found[" ".join(parts)] += 1
    return found


def name_entity(label: str) -> Entity:
    return Entity("name", normalize_title(label)[:120], label[:120])
