"""The common result of every extractor."""

import re
import unicodedata
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, Field

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u00ad\u200b\u2060\ufeff\ufffe\uffff]")


class ExtractionError(Exception):
    """The document can't be read. The message is written for the person who uploaded it."""


def clean(value) -> str:
    """Normalizes text and drops characters that PostgreSQL refuses or that nobody can see."""
    text = str(value if value is not None else "")
    text = text.encode("utf-8", "ignore").decode()  # lone surrogates
    text = _CONTROL.sub("", unicodedata.normalize("NFC", text)).replace("\u00a0", " ")
    lines = (re.sub(r"[ \t\r\v\f]+", " ", line).strip() for line in text.split("\n"))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


Clean = Annotated[str, BeforeValidator(clean)]
Kind = Literal["heading", "paragraph", "list_item", "table", "image", "note"]


class Table(BaseModel):
    header: list[Clean] = []
    rows: list[list[Clean]] = []
    sheet: Clean = ""
    # For spreadsheets: the cells this part covers, and formulas by cell address.
    range: str = ""
    formulas: dict[str, Clean] = {}

    def as_text(self) -> str:
        rows = [self.header, *self.rows] if self.header else self.rows
        return "\n".join(" | ".join(cell.replace("\n", " ") for cell in row) for row in rows)


class Block(BaseModel):
    kind: Kind
    text: Clean = ""
    # Heading level, or how deep a list item is nested. Both start at 1.
    level: int | None = None
    # The number or bullet in front of the text, such as "2.1" or "•".
    marker: Clean = ""
    page: int | None = None
    table: Table | None = None
    # File name of an extracted image, inside the output folder's `images`.
    image: str = ""
    ocr: bool = False


class Extraction(BaseModel):
    blocks: list[Block] = []
    page_count: int | None = None
    # What a "page" is, so that the interface can name it.
    page_kind: Literal["page", "slide", "sheet", ""] = ""
    preview_count: int = 0
    ocr_pages: int = 0
    ocr_confidence: float | None = None
    headers: list[Clean] = []
    footers: list[Clean] = []
    metadata: dict[str, Clean] = {}
    warnings: list[str] = Field(default_factory=list)

    def warn(self, message: str):
        if message not in self.warnings:
            self.warnings.append(message)


def table_blocks(rows, *, page=None, header=None, **extra) -> list[Block]:
    """A table block, or nothing when the table is empty."""
    table = Table(header=header or [], rows=rows, **extra)
    if not any(any(row) for row in [table.header, *table.rows]):
        return []
    return [Block(kind="table", text=table.as_text(), table=table, page=page)]


def section_trails(blocks: list[Block]) -> list[list[str]]:
    """For each block, the headings above it, outermost first. A heading is part of its own trail."""
    trail: list[tuple[int, str]] = []
    result = []
    for block in blocks:
        if block.kind == "heading":
            level = block.level or 1
            trail = [item for item in trail if item[0] < level]
            trail.append((level, f"{block.marker} {block.text}".strip()[:300]))
        result.append([title for _, title in trail])
    return result
