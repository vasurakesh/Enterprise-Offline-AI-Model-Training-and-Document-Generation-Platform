"""Extracts one file. Runs as its own process: python -m ai.documents.extract job.json

It prints one JSON object per line: progress while it works, then a result or an error.
"""

import json
import sys
import tempfile
from pathlib import Path

from .blocks import ExtractionError
from .context import Context


def extract(context: Context, key: str):
    """Fills `context.result`. `key` is a format from `formats.FORMATS`."""
    # Imported here so that a missing library only affects the formats that need it.
    from . import markup, office, pdf, sheets, slides, word

    if key in ("pdf", "png", "jpg", "tiff", "bmp"):
        pdf.extract_pdf(context)
    elif key in ("docx", "doc", "odt", "rtf"):
        source = context.source
        if key != "docx":
            context.report(3, "Converting the file")
            source = office.convert(source, "docx", context.work)
        word.extract_docx(context, source)
        _preview(context, "page")
    elif key in ("pptx", "ppt", "odp"):
        source = context.source
        if key != "pptx":
            context.report(3, "Converting the file")
            source = office.convert(source, "pptx", context.work)
        slides.extract_pptx(context, source)
        _preview(context, "slide")
    elif key in ("xlsx", "xls", "ods"):
        source = context.source
        if key != "xlsx":
            context.report(3, "Converting the file")
            source = office.convert(source, "xlsx", context.work)
        sheets.extract_xlsx(context, source)
    else:
        context.report(10, "Reading the file")
        {
            "csv": sheets.extract_csv,
            "html": markup.extract_html,
            "md": markup.extract_markdown,
            "txt": markup.extract_text,
            "json": markup.extract_json,
            "xml": markup.extract_xml,
        }[key](context)
    if not context.result.blocks:
        context.result.warn("No text was found in this file.")


def _preview(context: Context, kind: str):
    """Page pictures come from a PDF made by LibreOffice. The text is kept even when that fails."""
    from . import office, pdf

    context.report(70, "Laying out the pages")
    try:
        rendition = office.convert(context.source, "pdf", context.work)
        if kind == "page":
            pdf.assign_pages(context, rendition)
        else:
            pdf.render_previews(context, pdf.open_document(rendition))
    except ExtractionError:
        context.result.warn("Page pictures could not be made, so there is no preview.")


def _limit_resources(memory_bytes: int):
    try:
        import resource
    except ImportError:  # not available on Windows, where only developers run this
        return
    resource.setrlimit(resource.RLIMIT_AS, (memory_bytes, memory_bytes))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_FSIZE, (4 * 1024**3, 4 * 1024**3))


def main(job_file: str):
    job = json.loads(Path(job_file).read_text())
    output = Path(job["output"])

    # Libraries sometimes print. Only this function may write to the channel the parent reads.
    channel, sys.stdout = sys.stdout, sys.stderr

    def send(**message):
        print(json.dumps(message), file=channel, flush=True)

    _limit_resources(job["memory_bytes"])
    with tempfile.TemporaryDirectory(dir=job["work"]) as work:
        context = Context(
            source=Path(job["source"]),
            output=output,
            work=Path(work),
            languages=job["languages"],
            force_ocr=job["force_ocr"],
            max_pages=job["max_pages"],
        )
        context.report = lambda progress, step: send(progress=progress, step=step)
        try:
            extract(context, job["format"])
        except ExtractionError as exc:
            send(error=str(exc))
            return
        except MemoryError:
            send(error="The document needs more memory than one document may use.")
            return
        (output / "content.json").write_text(context.result.model_dump_json(), encoding="utf-8")
    send(done=True)


if __name__ == "__main__":
    main(sys.argv[1])
