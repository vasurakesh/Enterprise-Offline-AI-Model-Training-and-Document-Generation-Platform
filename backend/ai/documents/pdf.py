"""PDF files and scans, and page pictures for the preview."""

import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import pymupdf

from . import ocr
from .blocks import Block, ExtractionError, clean, table_blocks
from .context import Context
from .headings import BULLET, NUMBER, is_multilevel, looks_like_heading, marker_depth, split_marker

pymupdf.TOOLS.mupdf_display_errors(False)
pymupdf.TOOLS.mupdf_display_warnings(False)

EDGE = 0.11  # headers and footers are looked for in this share of the page height
OCR_DPI = 300
MAX_PIXELS_PER_SIDE = 6000


@dataclass
class Line:
    text: str
    size: float
    bold: bool
    box: pymupdf.Rect
    page: int
    page_height: float

    @property
    def edge(self) -> str:
        if self.box.y1 < self.page_height * EDGE:
            return "header"
        return "footer" if self.box.y0 > self.page_height * (1 - EDGE) else ""


def open_document(path: Path) -> pymupdf.Document:
    try:
        document = pymupdf.open(path)
        if document.needs_pass:
            raise ExtractionError("The PDF is password-protected. Remove the password and upload it again.")
        if not document.page_count:
            raise ExtractionError("The file has no pages.")
        return document
    except (RuntimeError, ValueError) as exc:  # pymupdf's errors derive from these
        raise ExtractionError("The file is damaged and can't be opened.") from exc


def render_previews(context: Context, document: pymupdf.Document, start=80, end=95):
    """Saves a picture of each page, so the browser never has to open the original file."""
    folder = context.output / "pages"
    folder.mkdir(exist_ok=True)
    count = min(document.page_count, context.max_preview_pages)
    for index in range(count):
        page = document[index]
        longest = max(page.rect.width, page.rect.height) or 1
        zoom = min(1400 / longest, 1100 / (page.rect.width or 1))
        picture = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
        picture.save(folder / f"{index + 1:04d}.jpg", jpg_quality=75)
        context.report(start + (end - start) * (index + 1) // count, "Preparing the preview")
    context.result.preview_count = count
    if count < document.page_count:
        context.result.warn(f"The preview shows the first {count} pages.")


def extract_pdf(context: Context):
    document = open_document(context.source)
    result = context.result
    result.page_count, result.page_kind = document.page_count, "page"
    pages = min(document.page_count, context.max_pages)
    if pages < document.page_count:
        result.warn(f"Only the first {pages} of {document.page_count} pages were read.")
    embedded = document.metadata or {}
    for key in ("title", "author", "subject", "keywords", "creationDate", "modDate"):
        if embedded.get(key):
            result.metadata[key] = embedded[key]

    # Each page becomes a list of lines and ready blocks, in reading order.
    content: list[list[Line | Block]] = []
    confidences = []
    for index in range(pages):
        page = document[index]
        if context.force_ocr or _needs_ocr(page, document.is_pdf):
            context.report(5 + 75 * index // pages, f"Recognizing text on page {index + 1} of {pages}")
            blocks, confidence = _scan_page(context, page, index + 1)
            content.append(blocks)
            result.ocr_pages += 1
            if confidence is not None:
                confidences.append(confidence)
        else:
            context.report(5 + 75 * index // pages, f"Reading page {index + 1} of {pages}")
            content.append(_read_page(context, document, page, index + 1))
    if confidences:
        result.ocr_confidence = round(sum(confidences) / len(confidences), 1)
        if result.ocr_confidence < 65:
            result.warn("The scan is hard to read, so the recognized text may have many mistakes.")
    if result.ocr_pages and not confidences and not any(content):
        result.warn("No text was found on the scanned pages.")

    _take_furniture(context, content)
    lines = [item for page in content for item in page if isinstance(item, Line)]
    levels = _heading_levels(lines)
    for page in content:
        _assemble(context, page, levels)
    _join_across_pages(result.blocks)
    render_previews(context, document)


# ------------------------------------------------------------------ one page


def _needs_ocr(page, is_pdf: bool) -> bool:
    if not is_pdf:  # an image file
        return True
    text = page.get_text().strip()
    if len(text) > 40:
        # Fonts without a character map come out as replacement characters.
        return text.count("\ufffd") > len(text) * 0.2
    area = abs(page.rect) or 1
    return any(abs(pymupdf.Rect(info["bbox"]) & page.rect) > area * 0.3 for info in page.get_image_info())


def _scan_page(context: Context, page, number: int) -> tuple[list[Block], float | None]:
    longest = max(page.rect.width, page.rect.height) or 1
    zoom = min(OCR_DPI / 72, MAX_PIXELS_PER_SIDE / longest)
    image = context.work / "scan.png"
    page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False, colorspace=pymupdf.csGRAY).save(image)
    found = ocr.recognize(image, context.languages)
    image.unlink()
    groups: dict[tuple, list[ocr.OcrLine]] = {}
    for line in found.lines:
        # A numbered or bulleted line starts a new item, even inside one paragraph.
        key = (*line.paragraph, len(groups)) if NUMBER.match(line.text) or BULLET.match(line.text) else None
        if key is None:
            last = next(reversed(groups), None)
            key = last if last and last[:2] == line.paragraph else (*line.paragraph, len(groups))
        groups.setdefault(key, []).append(line)
    blocks = []
    for lines in groups.values():
        text = _join([line.text for line in lines])
        if len(re.sub(r"\W", "", text)) < 2:  # specks and rules read as punctuation
            continue
        block = _as_block(text, number, heading=len(lines) == 1 and looks_like_heading(text), level=1)
        block.ocr = True
        blocks.append(block)
    return blocks, found.confidence


def _read_page(context: Context, document, page, number: int) -> list[Line | Block]:
    items: list[tuple[pymupdf.Rect, Block]] = []
    boxes = []
    for table in _find_tables(page):
        rows = [[clean(cell) for cell in row] for row in table.extract()]
        # Double rules come out as empty columns.
        used = [index for index in range(len(rows[0])) if any(row[index] for row in rows)] if rows else []
        rows = [[row[index] for index in used] for row in rows]
        filled = sum(bool(cell) for row in rows for cell in row)
        if len(rows) < 2 or len(rows[0]) < 2 or filled < 3:
            continue
        has_header = all(rows[0]) and not any(re.fullmatch(r"[\d.,%\s-]+", cell) for cell in rows[0])
        blocks = table_blocks(
            rows[1:] if has_header else rows, header=rows[0] if has_header else None, page=number
        )
        box = pymupdf.Rect(table.bbox)
        boxes.append(box)
        items.extend((box, block) for block in blocks)

    lines = []
    flags = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES
    for block in page.get_text("dict", flags=flags)["blocks"]:
        for raw in block.get("lines", []):
            spans = [span for span in raw["spans"] if span["text"].strip()]
            text = clean("".join(span["text"] for span in raw["spans"]))
            if not text:
                continue
            box = pymupdf.Rect(raw["bbox"])
            middle = pymupdf.Point((box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2)
            if any(middle in area for area in boxes):
                continue
            letters = sum(len(span["text"]) for span in spans)
            size = max(spans, key=lambda span: len(span["text"]))["size"]
            bold = sum(len(s["text"]) for s in spans if s["flags"] & 16 or "bold" in s["font"].lower())
            previous = lines[-1] if lines else None
            # A tab or wide gap splits one visual line, for example between "2.1" and its title.
            if (
                previous
                and abs(previous.box.y1 - box.y1) < size * 0.3
                and -1 <= box.x0 - previous.box.x1 < size * 4
            ):
                previous.text = f"{previous.text} {text}"
                previous.box |= box
                previous.bold = previous.bold and bold > letters / 2
                continue
            lines.append(Line(text, round(size * 2) / 2, bold > letters / 2, box, number, page.rect.height))
    # Keep the order of the text, which follows columns, and put each table after the line above it.
    ordered: list[Line | Block] = list(lines)
    for box, block in sorted(items, key=lambda item: -item[0].y0):
        above = [
            index
            for index, line in enumerate(ordered)
            if isinstance(line, Line)
            and line.box.y1 <= box.y0 + line.size / 2
            and line.box.x0 < box.x1
            and line.box.x1 > box.x0
        ]
        ordered.insert(above[-1] + 1 if above else 0, block)

    before = len(context.result.blocks)
    for info in page.get_images(full=True):
        try:
            context.add_image(document.extract_image(info[0])["image"], page=number)
        except (RuntimeError, ValueError, KeyError):
            continue
    ordered.extend(context.result.blocks[before:])
    del context.result.blocks[before:]
    return ordered


def _find_tables(page):
    """Finds ruled tables. Pages without drawn lines are skipped, because the search is slow."""
    if len(page.get_cdrawings()) < 2:
        return []
    try:
        return page.find_tables().tables
    except Exception:  # table search is best effort: the text is still read
        return []


# ------------------------------------------------------------------ the whole document


def _take_furniture(context: Context, content):
    """Moves lines that repeat at the top or bottom of pages out of the text."""
    if len(content) < 2:
        return
    seen = Counter()
    pattern = lambda text: re.sub(r"\d+", "#", text.lower())  # noqa: E731
    for page in content:
        seen.update(
            {(item.edge, pattern(item.text)) for item in page if isinstance(item, Line) and item.edge}
        )
    needed = max(2, len(content) * 0.4)
    repeated = {key for key, count in seen.items() if count >= needed}
    for page in content:
        for item in [item for item in page if isinstance(item, Line) and item.edge]:
            if (item.edge, pattern(item.text)) in repeated:
                target = context.result.headers if item.edge == "header" else context.result.footers
                if pattern(item.text) not in map(pattern, target) and len(target) < 5:
                    target.append(item.text)
                page.remove(item)


def _heading_levels(lines: list[Line]) -> dict[tuple[float, bool], int]:
    """Maps the text styles used for headings to levels, judged against the most common text size."""
    weight = Counter()
    for line in lines:
        weight[line.size] += len(line.text)
    if not weight:
        return {}
    body = weight.most_common(1)[0][0]
    sizes = sorted({line.size for line in lines if line.size >= body * 1.12}, reverse=True)
    levels = {(size, bold): min(rank, 6) for rank, size in enumerate(sizes, 1) for bold in (True, False)}
    # Bold lines in the body size are the lowest heading, unless most of the text is bold.
    bold = sum(len(line.text) for line in lines if line.bold)
    if bold < sum(len(line.text) for line in lines) * 0.4:
        levels[(body, True)] = min(len(sizes) + 1, 6)
    return levels


def _join(texts: list[str]) -> str:
    joined = ""
    for text in texts:
        if re.search(r"[a-z]-$", joined) and text[:1].islower():
            joined = joined[:-1] + text  # a word split at the end of a line
        else:
            joined = f"{joined} {text}" if joined else text
    return joined


def _as_block(text: str, page: int, *, heading=False, level=1) -> Block:
    marker, rest = split_marker(text)
    if heading:
        if marker[:1].isdigit():
            level = max(level, marker_depth(marker))
        return Block(kind="heading", text=rest, marker=marker, level=min(level, 6), page=page)
    if marker:
        kind = "paragraph" if is_multilevel(marker) else "list_item"
        return Block(kind=kind, text=rest, marker=marker, level=marker_depth(marker), page=page)
    return Block(kind="paragraph", text=text, page=page)


def _assemble(context: Context, page: list[Line | Block], levels):
    """Joins lines into paragraphs and decides which of them are headings."""
    group: list[Line] = []

    def flush():
        if not group:
            return
        text = _join([line.text for line in group])
        level = levels.get((group[0].size, group[0].bold))
        heading = bool(
            level
            and len(text) <= 200
            and len(group) <= 3
            and any(char.isalpha() for char in text)
            and (text[-1] not in ".;,:" or group[0].size > 1.3 * min(size for size, _ in levels))
        )
        context.add(_as_block(text, group[0].page, heading=heading, level=level or 1))
        group.clear()

    for item in page:
        if isinstance(item, Block):
            flush()
            context.add(item)
            continue
        if group:
            last = group[-1]
            gap = item.box.y0 - last.box.y1
            height = max(last.box.height, 1)
            same = (
                item.size == last.size
                and item.bold == last.bold
                and -height < gap < height * 0.55
                and not NUMBER.match(item.text)
                and not BULLET.match(item.text)
            )
            if not same:
                flush()
        group.append(item)
    flush()


def _join_across_pages(blocks: list[Block]):
    """Joins a paragraph that continues on the next page. It keeps the page it starts on."""
    index = 1
    while index < len(blocks):
        first, second = blocks[index - 1], blocks[index]
        if (
            first.kind in ("paragraph", "list_item")
            and second.kind == "paragraph"
            and not second.marker
            and first.page is not None
            and second.page == first.page + 1
            and first.text
            and first.text[-1] not in ".:;!?"
            and second.text[:1].islower()
        ):
            first.text = _join([first.text, second.text])
            del blocks[index]
        else:
            index += 1


# ------------------------------------------------------------------ page numbers for office files


def assign_pages(context: Context, rendition: Path):
    """Gives blocks page numbers by finding their text in the PDF that LibreOffice made of the file."""
    document = open_document(rendition)
    squeeze = lambda text: re.sub(r"\W+", "", text).lower()  # noqa: E731
    text, starts = "", []
    for page in document:
        starts.append(len(text))
        text += squeeze(page.get_text())
    context.result.page_count, context.result.page_kind = document.page_count, "page"
    position, current = 0, 1
    for block in context.result.blocks:
        source = block.text
        if block.table:
            cells = [cell for row in [block.table.header, *block.table.rows] for cell in row if cell]
            source = cells[0] if cells else ""
        needle = squeeze(source)[:60]
        found = text.find(needle, position) if len(needle) >= 4 else -1
        # Short text can match far away by chance, so it may only move ahead a little.
        if found >= 0 and (len(needle) >= 25 or found - position < 3000):
            position = found + len(needle)
            current = sum(start <= found for start in starts)
        block.page = current
    render_previews(context, document)
