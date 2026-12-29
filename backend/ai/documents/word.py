"""Word documents. Other text formats are converted to .docx first."""

import re

import docx
from docx.oxml.ns import qn

from .blocks import Block, ExtractionError, clean, table_blocks
from .context import Context
from .headings import split_marker

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_SKIP = {
    W + "del",
    W + "moveFrom",
    W + "txbxContent",
    W + "instrText",
    "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback",
}


def text_of(node) -> str:
    """Visible text, including inserted text and links that python-docx's own `text` leaves out."""
    parts = []

    def walk(element):
        for child in element:
            if child.tag in _SKIP or not isinstance(child.tag, str):
                continue
            if child.tag == W + "t":
                parts.append(child.text or "")
            elif child.tag == W + "tab":
                parts.append("\t")
            elif child.tag in (W + "br", W + "cr"):
                parts.append("\n")
            elif child.tag == W + "noBreakHyphen":
                parts.append("-")
            else:
                walk(child)

    walk(node)
    return clean("".join(parts))


def _value(parent, path, default=None):
    node = parent.find(path) if parent is not None else None
    return node.get(W + "val") if node is not None else default


class Numbering:
    """Works out automatic numbers such as "2.1" or "(a)", which Word calculates and does not store."""

    def __init__(self, document):
        self.levels: dict[str, dict[int, tuple[str, str, int]]] = {}
        self.counters: dict[str, dict[int, int]] = {}
        self.abstract: dict[str, str] = {}
        try:
            root = document.part.numbering_part.element
        except (KeyError, NotImplementedError, AttributeError):
            return
        definitions = {
            node.get(W + "abstractNumId"): {
                int(level.get(W + "ilvl")): self._level(level) for level in node.findall(W + "lvl")
            }
            for node in root.findall(W + "abstractNum")
        }
        for node in root.findall(W + "num"):
            key, abstract = node.get(W + "numId"), _value(node, W + "abstractNumId", "")
            levels = dict(definitions.get(abstract, {}))
            restarts = False
            for override in node.findall(W + "lvlOverride"):
                index = int(override.get(W + "ilvl"))
                if override.find(W + "lvl") is not None:
                    levels[index] = self._level(override.find(W + "lvl"))
                start = _value(override, W + "startOverride")
                if start is not None and index in levels:
                    levels[index] = (*levels[index][:2], int(start))
                    restarts = True
            self.levels[key] = levels
            # Lists that share a definition continue each other's numbers unless one restarts.
            self.abstract[key] = f"{abstract}/{key}" if restarts else abstract

    @staticmethod
    def _level(node):
        return (
            _value(node, W + "numFmt", "decimal"),
            _value(node, W + "lvlText", ""),
            int(_value(node, W + "start", "1") or 1),
        )

    @staticmethod
    def _format(number: int, style: str) -> str:
        if style in ("lowerLetter", "upperLetter"):
            letter = chr(97 + (number - 1) % 26) * ((number - 1) // 26 + 1)
            return letter if style == "lowerLetter" else letter.upper()
        if style in ("lowerRoman", "upperRoman"):
            result = ""
            for value, sign in zip(
                (1000, 900, 500, 400, 100, 90, 50, 40, 10, 9, 5, 4, 1),
                ("m", "cm", "d", "cd", "c", "xc", "l", "xl", "x", "ix", "v", "iv", "i"),
                strict=True,
            ):
                result += sign * (number // value)
                number %= value
            return result if style == "lowerRoman" else result.upper()
        return f"{number:02d}" if style == "decimalZero" else str(number)

    def next(self, num_id: str, level: int) -> str | None:
        """Counts one item and returns its marker, or None when the list does not exist."""
        levels = self.levels.get(num_id)
        if not levels or level not in levels:
            return None
        style, pattern, start = levels[level]
        if style == "bullet":
            return "•"
        if style == "none":
            return ""
        counters = self.counters.setdefault(self.abstract[num_id], {})
        counters[level] = counters.get(level, start - 1) + 1
        for deeper in [key for key in counters if key > level]:
            del counters[deeper]

        def place(match):
            index = int(match[1]) - 1
            style, _, start = levels.get(index, ("decimal", "", 1))
            return self._format(counters.setdefault(index, start), style)

        return re.sub(r"%(\d)", place, pattern).strip()


class Styles:
    """Reads heading levels and list settings, following the styles a style is based on."""

    def __init__(self, document):
        self.nodes = {node.get(W + "styleId"): node for node in document.styles.element.findall(W + "style")}

    def chain(self, style_id):
        seen = set()
        while style_id and style_id in self.nodes and style_id not in seen:
            seen.add(style_id)
            yield self.nodes[style_id]
            style_id = _value(self.nodes[style_id], W + "basedOn")

    def heading_level(self, paragraph) -> int | None:
        style_id = _value(paragraph, f"{W}pPr/{W}pStyle")
        outline = _value(paragraph, f"{W}pPr/{W}outlineLvl")
        for node in self.chain(style_id):
            name = (_value(node, W + "name") or "").lower()
            if match := re.match(r"heading (\d)", name):
                return min(int(match[1]), 6)
            if name == "title":
                return 1
            if outline is None:
                outline = _value(node, f"{W}pPr/{W}outlineLvl")
        return int(outline) + 1 if outline is not None and int(outline) < 6 else None

    def list_position(self, paragraph) -> tuple[str, int] | None:
        """(list id, zero-based level), from the paragraph itself or else from its style."""
        style_id = _value(paragraph, f"{W}pPr/{W}pStyle")
        number, level = None, None
        for node in [paragraph, *self.chain(style_id)]:
            settings = node.find(f"{W}pPr/{W}numPr")
            if settings is None:
                continue
            number = number or _value(settings, W + "numId")
            level = level if level is not None else _value(settings, W + "ilvl")
            if number and level is not None:
                break
        return (number, int(level or 0)) if number and number != "0" else None


def _table_rows(node) -> list[list[str]]:
    """Cell text by row. A cell merged downwards is repeated, so that every row keeps its label."""
    rows, above = [], {}
    for row in node.iter(W + "tr"):
        if next(row.iterancestors(W + "tbl")) is not node:
            continue  # a row of a table inside this one
        cells, column = [], 0
        for cell in row.iter(W + "tc"):
            if next(cell.iterancestors(W + "tr")) is not row:
                continue
            settings = cell.find(W + "tcPr")
            span = int(_value(settings, W + "gridSpan", "1") or 1)
            merge = settings.find(W + "vMerge") if settings is not None else None
            if merge is not None and merge.get(W + "val") != "restart":
                text = above.get(column, "")
            else:
                text = "\n".join(filter(None, (text_of(p) for p in cell.iter(W + "p"))))
            if merge is not None:
                above[column] = text
            else:
                above.pop(column, None)
            cells += [text] + [""] * (span - 1)
            column += span
        rows.append(cells)
    width = max((len(row) for row in rows), default=0)
    return [row + [""] * (width - len(row)) for row in rows]


def _body_items(node):
    """Paragraphs and tables in order, including those inside content controls."""
    for child in node:
        if child.tag in (W + "p", W + "tbl"):
            yield child
        elif child.tag in (W + "sdt", W + "sdtContent", W + "customXml", W + "ins"):
            yield from _body_items(child)


def extract_docx(context: Context, path=None):
    try:
        document = docx.Document(path or context.source)
        body = document.element.body
    except Exception as exc:  # python-docx raises many kinds of errors for damaged files
        raise ExtractionError("The Word file is damaged and can't be opened.") from exc
    result, styles, numbering = context.result, Styles(document), Numbering(document)
    properties = document.core_properties
    for key, value in {
        "title": properties.title,
        "author": properties.author,
        "subject": properties.subject,
        "keywords": properties.keywords,
        "creationDate": properties.created,
        "modDate": properties.modified,
    }.items():
        if value:
            result.metadata[key] = str(value)

    def add_paragraph(node):
        text = text_of(node)
        level, position = styles.heading_level(node), styles.list_position(node)
        marker = numbering.next(*position) if position and text else None
        if text and level:
            typed, rest = split_marker(text) if marker is None else ("", text)
            typed, rest = (typed, rest) if typed[:1].isdigit() else ("", text)
            context.add(Block(kind="heading", text=rest, marker=marker or typed, level=level))
        elif text and marker is not None:
            kind = "paragraph" if re.match(r"\d+\.\d", marker) else "list_item"
            context.add(Block(kind=kind, text=text, marker=marker, level=position[1] + 1))
        elif text:
            context.add(Block(kind="paragraph", text=text))
        for box in node.iter(W + "txbxContent"):
            if not any(parent.tag in _SKIP - {W + "txbxContent"} for parent in box.iterancestors()):
                add_items(box)
        for picture in node.iter("{http://schemas.openxmlformats.org/drawingml/2006/main}blip"):
            part = document.part.related_parts.get(picture.get(qn("r:embed")))
            if part is not None:
                described = next(node.iter(qn("wp:docPr")), None)
                caption = clean(described.get("descr")) if described is not None else ""
                context.add_image(part.blob, caption=caption)

    def add_items(parent):
        for node in _body_items(parent):
            if node.tag == W + "p":
                add_paragraph(node)
                continue
            rows = _table_rows(node)
            has_header = len(rows) > 1 and all(rows[0])
            context.add(
                *table_blocks(rows[1:] if has_header else rows, header=rows[0] if has_header else None)
            )

    context.report(10, "Reading the text")
    add_items(body)
    _add_notes(context, document)
    for section in document.sections:
        for part, target in ((section.header, result.headers), (section.footer, result.footers)):
            if part.is_linked_to_previous:
                continue
            text = clean(" ".join(filter(None, (text_of(p) for p in part._element.iter(W + "p")))))
            if text and text not in target and len(target) < 5:
                target.append(text)


def _add_notes(context: Context, document):
    from lxml import etree

    for relation in document.part.rels.values():
        if relation.is_external or not relation.reltype.endswith(("/footnotes", "/endnotes")):
            continue
        parser = etree.XMLParser(resolve_entities=False, no_network=True)
        for note in etree.fromstring(relation.target_part.blob, parser):
            if note.get(W + "type"):  # separators
                continue
            text = clean(" ".join(filter(None, (text_of(p) for p in note.iter(W + "p")))))
            if text:
                context.add(Block(kind="note", text=text, marker=note.get(W + "id") or ""))
