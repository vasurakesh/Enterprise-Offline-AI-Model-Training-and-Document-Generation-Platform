"""Web pages, Markdown, XML, JSON and plain text."""

import json
import re

import lxml.html
from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring
from markdown_it import MarkdownIt

from .blocks import Block, ExtractionError, clean, table_blocks
from .context import Context
from .headings import is_multilevel, looks_like_heading, marker_depth, split_marker
from .textfile import read_text

_DROP = {"script", "style", "noscript", "template", "nav", "svg", "iframe", "form", "button", "head"}
_CONTAINERS = {
    "html", "body", "div", "section", "article", "main", "header", "footer", "aside", "center", "figure",
    "ul", "ol", "dl", "blockquote", "details", "fieldset", "address",
}  # fmt: skip
MAX_BLOCKS = 100_000


def extract_html(context: Context, text: str | None = None):
    text = read_text(context.source) if text is None else text
    text = re.sub(r"^\s*<\?xml[^>]*\?>", "", text)
    if not text.strip():
        raise ExtractionError("The file has no text.")
    try:
        root = lxml.html.document_fromstring(text)
    except (ValueError, lxml.etree.LxmlError) as exc:
        raise ExtractionError("The web page can't be read.") from exc
    title = clean(root.findtext(".//title"))
    if title:
        context.result.metadata["title"] = title
    _walk(context, root, 0)


def _inline(node) -> str:
    """Text of an element without nested lists, tables or scripts."""
    parts = [node.text or ""]
    for child in node:
        if isinstance(child.tag, str) and child.tag not in _DROP | {"ul", "ol", "table"}:
            parts.append("\n" if child.tag == "br" else _inline(child))
        parts.append(child.tail or "")
    return "".join(parts)


def _squash(text: str) -> str:
    return clean(re.sub(r"\s+", " ", text))


def _walk(context: Context, node, depth: int):
    loose = [node.text or ""]

    def flush():
        text = _squash("".join(loose))
        loose.clear()
        if text:
            context.add(Block(kind="paragraph", text=text))

    number = 0
    for child in node:
        tag = child.tag if isinstance(child.tag, str) else ""
        if not tag or tag in _DROP:
            pass
        elif re.fullmatch(r"h[1-6]", tag):
            flush()
            marker, rest = split_marker(_squash(_inline(child)))
            if not marker[:1].isdigit():
                marker, rest = "", _squash(_inline(child))
            if rest:
                context.add(Block(kind="heading", text=rest, marker=marker, level=int(tag[1])))
        elif tag == "table":
            flush()
            rows = [
                [_squash(cell.text_content()) for cell in row if cell.tag in ("td", "th")]
                for row in child.iter("tr")
            ]
            rows = [row for row in rows if row]
            first = next(child.iter("tr"), None)
            header = first is not None and len(rows) > 1 and all(cell.tag == "th" for cell in first)
            context.add(*table_blocks(rows[1:] if header else rows, header=rows[0] if header else None))
        elif tag == "li":
            flush()
            number += 1
            marker = f"{number}." if node.tag == "ol" else "•"
            if text := _squash(_inline(child)):
                context.add(Block(kind="list_item", text=text, marker=marker, level=max(depth, 1)))
            for nested in child.iter("ul", "ol"):
                if next(nested.iterancestors("li"), None) is child:
                    _walk(context, nested, depth + 1)
        elif tag == "pre":
            flush()
            context.add(Block(kind="paragraph", text=child.text_content()))
        elif tag in _CONTAINERS or any(
            isinstance(inner.tag, str) and re.fullmatch(r"h[1-6]|p|table|ul|ol|div", inner.tag)
            for inner in child.iterdescendants()
        ):
            flush()
            _walk(context, child, depth + (tag in ("ul", "ol")))
        elif tag in ("p", "dt", "dd", "figcaption", "caption", "summary"):
            flush()
            if text := _squash(_inline(child)):
                context.add(Block(kind="paragraph", text=text))
        else:
            loose.append(" " if tag == "br" else _inline(child))
        loose.append(child.tail or "")
    flush()


def extract_markdown(context: Context):
    text = re.sub(r"\A---\n.*?\n---\n", "", read_text(context.source), flags=re.DOTALL)
    extract_html(context, MarkdownIt("commonmark", {"html": False}).enable("table").render(text) or " ")


def extract_text(context: Context):
    for part in re.split(r"\n\s*\n", read_text(context.source).replace("\r\n", "\n").replace("\f", "\n\n")):
        lines = [clean(line) for line in part.split("\n") if line.strip()]
        group: list[str] = []

        def flush(group=group):
            if group:
                # A short line was ended on purpose, for example in an address. A long one was wrapped.
                text = "".join(f"{line}{chr(10) if len(line) < 50 else ' '}" for line in group).strip()
                marker, rest = split_marker(text)
                if looks_like_heading(text):
                    context.add(Block(kind="heading", text=rest, marker=marker, level=marker_depth(marker)))
                elif marker:
                    kind = "paragraph" if is_multilevel(marker) else "list_item"
                    context.add(Block(kind=kind, text=rest, marker=marker, level=marker_depth(marker)))
                else:
                    context.add(Block(kind="paragraph", text=text))
                group.clear()

        for line in lines:
            if group and (split_marker(line)[0] or looks_like_heading(line) or looks_like_heading(group[0])):
                flush()
            group.append(line)
        flush()


# ------------------------------------------------------------------ data files


def _scalar(value) -> bool:
    return not isinstance(value, dict | list)


def _text(value) -> str:
    return "" if value is None else json.dumps(value) if isinstance(value, bool) else str(value)


def _records(value) -> bool:
    """True for a list of flat objects, which reads best as a table."""
    return (
        isinstance(value, list)
        and len(value) > 1
        and all(isinstance(item, dict) and item and all(map(_scalar, item.values())) for item in value)
    )


def _add_data(context: Context, name: str, value, level: int):
    if len(context.result.blocks) > MAX_BLOCKS:
        context.result.warn("The file is very large. Only the first part was read.")
        return
    if _scalar(value):
        if text := _text(value):
            context.add(Block(kind="paragraph", text=f"{name}: {text}" if name else text))
        return
    if name:
        context.add(Block(kind="heading", text=name, level=min(level, 6)))
    if _records(value):
        header = list(dict.fromkeys(key for item in value for key in item))
        rows = [[_text(item.get(key)) for key in header] for item in value]
        for start in range(0, len(rows), 100):
            context.add(*table_blocks(rows[start : start + 100], header=header))
        return
    items = (
        value.items()
        if isinstance(value, dict)
        else ((f"{name or 'Item'} {i}", v) for i, v in enumerate(value, 1))
    )
    if isinstance(value, list) and all(map(_scalar, value)):
        context.add(*(Block(kind="list_item", text=_text(v), marker="•", level=1) for v in value if _text(v)))
        return
    # Simple values first, so that they don't end up under the heading of a nested object.
    for key, item in sorted(items, key=lambda pair: not _scalar(pair[1])):
        _add_data(context, str(key), item, level + 1)


def extract_json(context: Context):
    try:
        data = json.loads(read_text(context.source))
        _add_data(context, "", data, 0)
    except RecursionError as exc:
        raise ExtractionError("The JSON file is nested too deeply.") from exc
    except ValueError as exc:
        raise ExtractionError("The JSON file is not valid.") from exc


def extract_xml(context: Context):
    def convert(node):
        children = list(node)
        attributes = {key.split("}")[-1]: value for key, value in node.attrib.items()}
        if not children and not attributes:
            return (node.text or "").strip()
        result: dict = dict(attributes)
        if text := (node.text or "").strip():
            result["text"] = text
        groups: dict[str, list] = {}
        for child in children:
            groups.setdefault(child.tag.split("}")[-1], []).append(convert(child))
        for key, values in groups.items():
            result[key] = values[0] if len(values) == 1 else values
        return result

    try:
        root = fromstring(context.source.read_bytes(), forbid_dtd=False)
        _add_data(context, root.tag.split("}")[-1], convert(root), 1)
    except DefusedXmlException as exc:
        raise ExtractionError("The XML file uses entities, which are refused for safety.") from exc
    except RecursionError as exc:
        raise ExtractionError("The XML file is nested too deeply.") from exc
    except (ValueError, SyntaxError) as exc:  # ParseError is a SyntaxError
        raise ExtractionError("The XML file is not valid.") from exc
