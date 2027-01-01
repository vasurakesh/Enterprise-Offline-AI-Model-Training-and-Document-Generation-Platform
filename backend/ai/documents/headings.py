"""Rules shared by the formats that don't mark their own headings and lists."""

import re

# "2.1 Scope", "3) Method", "IV. Results", "Annexure A"
# A line such as "15 May 2026" begins with a date, not with a number for it.
_DATE = r"\d{1,2}\s+(?i:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?,?\s+\d{4}\b"
NUMBER = re.compile(
    rf"^(?!{_DATE})"
    r"(?P<marker>\d{1,3}(?:\.\d{1,3}){0,5}[.)]?|[IVXL]{1,6}[.)]|\([a-z0-9]{1,4}\)|[a-zA-Z][.)])\s+(?=\S)"
)
BULLET = re.compile(r"^(?P<marker>[•‣▪●○◦■□➢➤✓*–—-])\s+(?=\S)")


def split_marker(text: str) -> tuple[str, str]:
    """Splits "2.1 Scope" into ("2.1", "Scope"). The marker is empty when there is none."""
    match = NUMBER.match(text) or BULLET.match(text)
    return (match["marker"], text[match.end() :]) if match else ("", text)


def marker_depth(marker: str) -> int:
    digits = marker.rstrip(".)")
    return digits.count(".") + 1 if digits[:1].isdigit() else 1


def is_multilevel(marker: str) -> bool:
    """True for "2.1", which numbers a section or clause, and false for "2." or a bullet."""
    return bool(re.match(r"\d+\.\d", marker))


def looks_like_heading(text: str) -> bool:
    """For text without any formatting: short capitals, or a short numbered title."""
    if not 3 <= len(text) <= 100 or "\n" in text or text[-1] in ".;,:?":
        return False
    letters = [char for char in text if char.isalpha()]
    if len(letters) >= 4 and all(char.isupper() for char in letters):
        return True
    marker, rest = split_marker(text)
    return bool(marker[:1].isdigit() and rest[:1].isupper() and len(rest.split()) <= 8)
