"""Finds reference numbers, subjects and dates in the first part of a document."""

import re
from datetime import date

from .blocks import Block

_REFERENCE = re.compile(
    r"\b(?:ref(?:erence)?|file|letter|memo|document|doc)\.?\s*(?:no|number|id)?\s*[.:]+\s*(?:no\.?\s*)?"
    r"(?P<value>(?=[^\s]*\d)[A-Z0-9][\w./()-]{3,60})",
    re.IGNORECASE,
)
_SUBJECT = re.compile(r"^(?:subject|sub|re)\s*[.:-]+\s*(?P<value>.{5,250})", re.IGNORECASE)
_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
_MONTH = r"(?P<month>jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
_DATES = [
    re.compile(r"\b(?P<year>(?:19|20)\d\d)-(?P<number>\d\d)-(?P<day>\d\d)\b"),
    # Day before month, as written in India, the United Kingdom and most other countries.
    re.compile(r"\b(?P<day>\d{1,2})[./-](?P<number>\d{1,2})[./-](?P<year>(?:19|20)\d\d)\b"),
    re.compile(rf"\b(?P<day>\d{{1,2}})(?:st|nd|rd|th)?\s+{_MONTH}\.?,?\s+(?P<year>(?:19|20)\d\d)\b", re.I),
    re.compile(rf"\b{_MONTH}\.?\s+(?P<day>\d{{1,2}})(?:st|nd|rd|th)?,?\s+(?P<year>(?:19|20)\d\d)\b", re.I),
]


def find_dates(text: str) -> list[tuple[int, int, str]]:
    """Every valid date in the text: where it starts and ends, and the date as YYYY-MM-DD."""
    found = []
    for pattern in _DATES:
        for match in pattern.finditer(text):
            parts = match.groupdict()
            month = (
                int(parts["number"]) if parts.get("number") else _MONTHS.index(parts["month"][:3].lower()) + 1
            )
            try:
                day = date(int(parts["year"]), month, int(parts["day"])).isoformat()
            except ValueError:
                continue
            found.append((match.start(), match.end(), day))
    return sorted(found)


def find_date(text: str) -> str | None:
    """The first valid date in the text, as YYYY-MM-DD."""
    found = find_dates(text)
    return found[0][2] if found else None


def find_details(blocks: list[Block]) -> dict[str, str]:
    details: dict[str, str] = {}
    lines = [line for block in blocks[:25] if block.kind != "table" for line in block.text.split("\n")]
    for index, line in enumerate(lines):
        if "reference" not in details and (match := _REFERENCE.search(line)):
            details["reference"] = match["value"].rstrip(".,;)")
        if "subject_line" not in details and (match := _SUBJECT.match(line)):
            details["subject_line"] = match["value"].strip()
        if "document_date" not in details and index < 15 and len(line) < 200 and (found := find_date(line)):
            details["document_date"] = found
    return details
