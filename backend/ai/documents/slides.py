"""Presentations. Older formats are converted to .pptx first."""

import pptx
from pptx.enum.shapes import MSO_SHAPE_TYPE, PP_PLACEHOLDER

from .blocks import Block, ExtractionError, clean, table_blocks
from .context import Context

TITLES = (PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE)
FURNITURE = (PP_PLACEHOLDER.DATE, PP_PLACEHOLDER.FOOTER, PP_PLACEHOLDER.SLIDE_NUMBER)


def _flatten(shapes):
    for shape in shapes:
        if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
            yield from _flatten(shape.shapes)
        else:
            yield shape


def extract_pptx(context: Context, path=None):
    try:
        deck = pptx.Presentation(path or context.source)
        slides = list(deck.slides)
    except Exception as exc:  # python-pptx raises many kinds of errors for damaged files
        raise ExtractionError("The presentation is damaged and can't be opened.") from exc
    result, properties = context.result, deck.core_properties
    for key, value in {
        "title": properties.title,
        "author": properties.author,
        "subject": properties.subject,
        "creationDate": properties.created,
        "modDate": properties.modified,
    }.items():
        if value:
            result.metadata[key] = str(value)
    result.page_count, result.page_kind = len(slides), "slide"
    for number, slide in enumerate(slides, 1):
        context.report(10 + 60 * number // len(slides), f"Reading slide {number} of {len(slides)}")
        title = slide.shapes.title
        text = clean(title.text_frame.text) if title is not None else ""
        context.add(Block(kind="heading", text=text or f"Slide {number}", level=1, page=number))
        shapes = sorted(_flatten(slide.shapes), key=lambda shape: (shape.top or 0, shape.left or 0))
        for shape in shapes:
            _add_shape(context, shape, number)
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
            notes = clean(slide.notes_slide.notes_text_frame.text)
            if notes:
                context.add(Block(kind="note", text=notes, page=number))


def _add_shape(context: Context, shape, number: int):
    if shape.is_placeholder:
        kind = shape.placeholder_format.type
        if kind in TITLES:
            return
        if kind in FURNITURE:
            text = clean(shape.text_frame.text) if shape.has_text_frame else ""
            footers = context.result.footers
            if kind == PP_PLACEHOLDER.FOOTER and text and text not in footers and len(footers) < 5:
                footers.append(text)
            return
    if getattr(shape, "has_table", False) and shape.has_table:
        rows = [[clean(cell.text) for cell in row.cells] for row in shape.table.rows]
        header = rows[0] if shape.table.first_row and len(rows) > 1 else None
        context.add(*table_blocks(rows[1:] if header else rows, header=header, page=number))
    elif getattr(shape, "has_chart", False) and shape.has_chart:
        _add_chart(context, shape.chart, number)
    elif shape.has_text_frame:
        paragraphs = [
            (p.level, clean("".join(run.text for run in p.runs))) for p in shape.text_frame.paragraphs
        ]
        paragraphs = [item for item in paragraphs if item[1]]
        listed = shape.is_placeholder and len(paragraphs) > 1
        for level, text in paragraphs:
            context.add(
                Block(kind="list_item", text=text, marker="•", level=level + 1, page=number)
                if listed
                else Block(kind="paragraph", text=text, page=number)
            )
    elif hasattr(shape, "image"):
        try:
            context.add_image(shape.image.blob, page=number)
        except (ValueError, KeyError, AttributeError):  # a linked picture that is not in the file
            return


def _add_chart(context: Context, chart, number: int):
    try:
        plot = chart.plots[0]
        names = [clean(series.name) for series in plot.series]
        columns = [[clean(value) for value in series.values] for series in plot.series]
        categories = [clean(item) for item in plot.categories]
    except (ValueError, KeyError, IndexError, AttributeError):
        return
    rows = [
        [label, *(column[i] if i < len(column) else "" for column in columns)]
        for i, label in enumerate(categories)
    ]
    title = (
        clean(chart.chart_title.text_frame.text)
        if chart.has_title and chart.chart_title.has_text_frame
        else ""
    )
    if title:
        context.add(Block(kind="paragraph", text=title, page=number))
    context.add(*table_blocks(rows, header=[title or "Chart", *names], page=number))
