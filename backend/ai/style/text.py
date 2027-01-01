"""Turns documents and plain text into the same simple parts, so that both are measured alike."""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from ai.documents.blocks import clean
from ai.documents.headings import looks_like_heading, split_marker
from ai.retrieval.keywords import WORD
from ai.retrieval.passages import SENTENCE_END

_sentence_end = re.compile(SENTENCE_END + r"[\"”’)]?\s+(?=\S)")
_word = re.compile(rf"{WORD}(?:['’-]{WORD})*")
_hash = re.compile(r"^(#{1,6})\s+(.+?)\s*#*$")
_bold_line = re.compile(r"^(?:\*\*|__)([^*_]{3,100})(?:\*\*|__):?$")
_typed_number = re.compile(r"^(\d{1,3}(?:\.\d{1,3})*[.)])\s+(?=\S)")
_emphasis = re.compile(r"(\*\*|__)(?=\S)(.+?)(?<=\S)\1")
_rule = re.compile(r"^\s*(?:[-*_]\s*){3,}$")
_table_rule = re.compile(r"^\s*\|?[\s:|-]*-{2,}[\s:|-]*$")


@dataclass
class Part:
    """A heading, paragraph, list item or table. `position` is its place in the document."""

    kind: str  # heading, paragraph, list_item or table
    text: str
    marker: str = ""
    level: int | None = None
    position: int = 0
    header: list[str] = field(default_factory=list)  # column names of a table


def words(text: str) -> list[str]:
    return _word.findall(text)


def sentences(text: str) -> list[str]:
    return [item for item in (piece.strip() for piece in _sentence_end.split(text)) if item]


def _numbered_kind(text: str) -> str:
    """A long numbered item is a numbered paragraph, as in official letters."""
    return "paragraph" if len(words(text)) >= 12 else "list_item"


def parts_from_blocks(blocks: Iterable) -> list[Part]:
    """From the stored content of a document. Images and speaker notes say nothing about style."""
    result = []
    for block in blocks:
        if block.kind == "table":
            header = (block.table or {}).get("header", [])
            result.append(
                Part("table", "", position=block.position, header=[cell for cell in header if cell])
            )
        elif block.kind in ("heading", "paragraph", "list_item") and block.text:
            kind, marker, text = block.kind, block.marker, block.text
            if kind == "paragraph" and not marker and (typed := _typed_number.match(text)):
                # Typed by hand in Word, where only real lists are stored as such.
                marker, text = typed[1], text[typed.end() :]
                kind = _numbered_kind(text)
            result.append(Part(kind, text, marker, block.level, block.position))
    return result


def _wrapped(line: str) -> bool:
    """Whether the paragraph goes on in the next line, because somebody broke the lines at a fixed width."""
    return 55 <= len(line) <= 120 and line[-1] not in ".!?:"


def _cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def parts_from_text(text: str) -> list[Part]:
    """From text that a person typed or a model wrote, with or without Markdown."""
    parts: list[Part] = []
    open_paragraph = False
    before = ""
    lines = clean(text).split("\n")
    for index, line in enumerate(lines):
        line, before = line.strip(), lines[index - 1].strip() if index else ""
        if open_paragraph and not _wrapped(before):
            open_paragraph = False
        if not line or _rule.match(line):
            open_paragraph = False
            continue
        if line.count("|") >= 2 or (line.startswith("|") and "|" in line[1:]):
            open_paragraph = False
            if not _table_rule.match(line):
                if not parts or parts[-1].kind != "table":
                    parts.append(Part("table", "", position=len(parts), header=_cells(line)))
            continue
        level = None
        alone = not open_paragraph and (index + 1 == len(lines) or not lines[index + 1].strip())
        if match := _hash.match(line):
            level, line = len(match[1]), match[2]
        elif match := _bold_line.match(line):
            level, line = 2, match[1].rstrip(":")
        elif alone and looks_like_heading(line):
            level = 1 if line.isupper() else 2
        line = _emphasis.sub(r"\2", line)
        marker, rest = split_marker(line)
        if level is not None:
            parts.append(Part("heading", rest, marker, level, len(parts)))
            open_paragraph = False
        elif marker:
            kind = _numbered_kind(rest) if marker[0].isdigit() else "list_item"
            parts.append(Part(kind, rest, marker, 1, len(parts)))
            open_paragraph = True
        elif open_paragraph:
            parts[-1].text += f"\n{line}"
        else:
            parts.append(Part("paragraph", line, position=len(parts)))
            open_paragraph = True
    return parts
