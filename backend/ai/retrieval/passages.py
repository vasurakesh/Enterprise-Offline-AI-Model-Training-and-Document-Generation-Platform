"""Cuts a document into passages.

Two sizes serve two purposes. Small passages are searched, because a short text matches a question more
precisely. Passages of one section share a `group`, and the whole group goes to the language model, because
an answer often needs the surrounding sentences.

Every passage also gets a context line with the document and its headings. It is indexed with the text, so
that "It is approved" can still be found by what "it" refers to.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

PASSAGE_TOKENS = 220
GROUP_TOKENS = 900
LEAD_IN_WORDS = 40  # a paragraph this short in front of a table explains it
# A full stop ends a sentence, but not in "pump set no. 3", "Rs. 500" or "Dr. Rao".
SENTENCE_END = (
    r"(?<=[.!?।])(?<!\b[Nn]o\.)(?<!\bNos\.)(?<!\bRef\.)(?<!\bRs\.)(?<!\b[DM]r\.)(?<!\bMrs\.)(?<!\bM/s\.)"
    r"(?<!\bi\.e\.)(?<!\be\.g\.)"
)
_sentence_end = re.compile(SENTENCE_END + r"\s+(?=\S)")


def estimate_tokens(text: str) -> int:
    """Roughly, and rather too many than too few. The real number depends on the model."""
    digits = sum(char.isdigit() for char in text)
    plain = sum(char.isascii() for char in text) - digits
    return int(plain / 4 + digits / 2 + (len(text) - plain - digits) / 1.5) + 1


@dataclass
class Passage:
    kind: str  # text, table or image
    text: str
    section: list[str]
    page: int | None
    page_end: int | None
    first_block: int
    last_block: int
    group: int = 0
    context: str = ""
    tokens: int = field(default=0)

    @property
    def indexed_text(self) -> str:
        return f"{self.context}\n{self.text}"


def _pieces(text: str, limit: int) -> list[str]:
    """Splits at sentence ends, and inside a sentence only when it is longer than a passage."""
    if estimate_tokens(text) <= limit:
        return [text]
    result, current = [], ""
    for sentence in _sentence_end.split(text):
        while estimate_tokens(sentence) > limit:
            cut = max(1, len(sentence) * limit // estimate_tokens(sentence))
            cut = sentence.rfind(" ", 1, cut + 1) if " " in sentence[1 : cut + 1] else cut
            if current:
                result.append(current)
                current = ""
            result.append(sentence[:cut].strip())
            sentence = sentence[cut:].strip()
        if current and estimate_tokens(f"{current} {sentence}") > limit:
            result.append(current)
            current = ""
        current = f"{current} {sentence}".strip()
    return [item for item in [*result, current] if item]


def _table_pieces(block, lead_in: str) -> list[str]:
    """Rows, with the column names repeated in every piece."""
    table = block.table or {}
    line = lambda row: " | ".join(" ".join(cell.split()) for cell in row)  # noqa: E731
    head = [f"Sheet: {table['sheet']}"] if table.get("sheet") else []
    head += [lead_in] if lead_in else []
    head += [line(table["header"])] if table.get("header") else []
    size = estimate_tokens("\n".join(head)) if head else 0
    if size > PASSAGE_TOKENS // 2:  # very wide tables
        head, size = [_pieces("\n".join(head), PASSAGE_TOKENS // 2)[0]], PASSAGE_TOKENS // 2
    result, rows, used = [], [], size
    for row in table.get("rows", []):
        for part in _pieces(line(row), PASSAGE_TOKENS - size):
            cost = estimate_tokens(part)
            if rows and used + cost > PASSAGE_TOKENS:
                result.append("\n".join([*head, *rows]))
                rows, used = [], size
            rows.append(part)
            used += cost
    if rows or not result:
        result.append("\n".join([*head, *rows]))
    return [item for item in result if item.strip()]


def _context(title: str, reference: str, section: list[str]) -> str:
    first = f"{title} ({reference})" if reference else title
    trail = [item for item in section if item.lower() != title.lower()]
    return " › ".join([first, *trail])[:600]


def build_passages(
    blocks: Iterable, *, title: str, reference: str = "", limit: int = 20_000
) -> list[Passage]:
    """`blocks` need kind, text, marker, page, section, table and position, in reading order."""
    passages: list[Passage] = []
    parts: list[tuple[str, object]] = []  # text waiting to become a passage, with its block
    childless = None  # a heading that nothing has followed yet

    def add(kind, text, first, last):
        passages.append(
            Passage(kind, text, list(first.section), first.page, last.page, first.position, last.position)
        )

    def flush():
        if parts:
            add("text", "\n".join(text for text, _ in parts), parts[0][1], parts[-1][1])
            parts.clear()

    def keep(heading, following):
        """A heading with nothing below it, such as a slide title, is content itself."""
        if heading and (following is None or following.section[: len(heading.section)] != heading.section):
            add("text", f"{heading.marker} {heading.text}".strip(), heading, heading)

    for block in blocks:
        if len(passages) >= limit:
            break
        if block.kind == "heading":
            flush()
            keep(childless, block)
            childless = block
            continue
        if not block.text.strip():
            continue
        keep(childless, block)
        childless = None
        if parts and parts[-1][1].section != block.section:
            flush()
        if block.kind == "table":
            lead_in = parts[-1][0] if parts and len(parts[-1][0].split()) <= LEAD_IN_WORDS else ""
            flush()
            for text in _table_pieces(block, lead_in):
                add("table", text, block, block)
            continue
        if block.kind == "image":
            flush()
            for text in _pieces(block.text, PASSAGE_TOKENS):
                add("image", text, block, block)
            continue
        text = f"{block.marker} {block.text}".strip()
        for piece in _pieces(f"Note: {text}" if block.kind == "note" else text, PASSAGE_TOKENS):
            if parts and estimate_tokens("\n".join([*(t for t, _ in parts), piece])) > PASSAGE_TOKENS:
                flush()
            parts.append((piece, block))
    flush()
    if len(passages) < limit:
        keep(childless, None)

    group = total = 0
    previous = None
    for passage in passages[:limit]:
        passage.tokens = estimate_tokens(passage.text)
        if previous is not None and (
            passage.section != previous.section or total + passage.tokens > GROUP_TOKENS
        ):
            group, total = group + 1, 0
        passage.group = group
        total += passage.tokens
        passage.context = _context(title, reference, passage.section)
        previous = passage
    return passages[:limit]
