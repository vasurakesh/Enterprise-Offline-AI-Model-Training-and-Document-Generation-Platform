"""Accepted file types, and checks that need no document library. Safe to run in the web server."""

import zipfile
from dataclasses import dataclass
from pathlib import Path

from .blocks import ExtractionError

MAX_UNPACKED_BYTES = 2 * 1024**3
MAX_ENTRIES = 20_000
MAX_RATIO = 200  # XML in office files seldom shrinks more than 50 times


@dataclass(frozen=True)
class Format:
    label: str
    group: str  # document, spreadsheet, presentation, web, data, image
    signature: str  # zip, ole, pdf, rtf, text, image
    mime: str
    # Part that must be in the ZIP file, or the declared type for OpenDocument.
    inside: str = ""


_OOXML = "application/vnd.openxmlformats-officedocument."
_ODF = "application/vnd.oasis.opendocument."
FORMATS = {
    "pdf": Format("PDF", "document", "pdf", "application/pdf"),
    "docx": Format("Word", "document", "zip", _OOXML + "wordprocessingml.document", "word/"),
    "doc": Format("Word 97-2003", "document", "ole", "application/msword"),
    "odt": Format("OpenDocument text", "document", "zip", _ODF + "text", "mimetype"),
    "rtf": Format("Rich text", "document", "rtf", "application/rtf"),
    "txt": Format("Plain text", "document", "text", "text/plain"),
    "md": Format("Markdown", "document", "text", "text/markdown"),
    "xlsx": Format("Excel", "spreadsheet", "zip", _OOXML + "spreadsheetml.sheet", "xl/"),
    "xls": Format("Excel 97-2003", "spreadsheet", "ole", "application/vnd.ms-excel"),
    "ods": Format("OpenDocument spreadsheet", "spreadsheet", "zip", _ODF + "spreadsheet", "mimetype"),
    "csv": Format("CSV", "spreadsheet", "text", "text/csv"),
    "pptx": Format("PowerPoint", "presentation", "zip", _OOXML + "presentationml.presentation", "ppt/"),
    "ppt": Format("PowerPoint 97-2003", "presentation", "ole", "application/vnd.ms-powerpoint"),
    "odp": Format("OpenDocument presentation", "presentation", "zip", _ODF + "presentation", "mimetype"),
    "html": Format("Web page", "web", "text", "text/html"),
    "xml": Format("XML", "data", "text", "application/xml"),
    "json": Format("JSON", "data", "text", "application/json"),
    "png": Format("PNG image", "image", "image", "image/png"),
    "jpg": Format("JPEG image", "image", "image", "image/jpeg"),
    "tiff": Format("TIFF image", "image", "image", "image/tiff"),
    "bmp": Format("BMP image", "image", "image", "image/bmp"),
}
ALIASES = {"jpeg": "jpg", "tif": "tiff", "htm": "html", "markdown": "md"}
_IMAGES = {
    "png": (b"\x89PNG\r\n\x1a\n",),
    "jpg": (b"\xff\xd8\xff",),
    "tiff": (b"II*\0", b"MM\0*"),
    "bmp": (b"BM",),
}


def extension(filename: str) -> str:
    suffix = Path(filename).suffix.lower().lstrip(".")
    suffix = ALIASES.get(suffix, suffix)
    if suffix not in FORMATS:
        raise ExtractionError(
            f"Files of type .{suffix} are not supported." if suffix else "The file has no type ending."
        )
    return suffix


def _signature(head: bytes) -> str:
    if head.startswith(b"PK\x03\x04"):
        return "zip"
    if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return "ole"
    if b"%PDF-" in head[:1024]:
        return "pdf"
    if head.startswith(b"{\\rtf"):
        return "rtf"
    if any(head.startswith(magic) for magics in _IMAGES.values() for magic in magics):
        return "image"
    if head.startswith((b"\xff\xfe", b"\xfe\xff")):  # UTF-16 text
        return "text"
    return "binary" if b"\0" in head else "text"


def check_file(path: Path, filename: str) -> str:
    """Returns the format key when the content matches the name, otherwise raises ExtractionError."""
    key = extension(filename)
    expected = FORMATS[key]
    with path.open("rb") as source:
        head = source.read(8192)
    if not head:
        raise ExtractionError("The file is empty.")
    found = _signature(head)
    if key == "doc" and found == "rtf":  # Word opens these, and they are common
        return "rtf"
    if found == "ole" and expected.signature == "zip":
        raise ExtractionError("The file is password-protected or was saved in an older format.")
    if found != expected.signature or (found == "image" and not head.startswith(_IMAGES[key])):
        raise ExtractionError(f"The content is not a {expected.label} file, although its name says so.")
    if found == "zip":
        _check_archive(path, expected)
    return key


def _check_archive(path: Path, expected: Format):
    """Refuses archives that unpack to an unreasonable size or hold another kind of document."""
    try:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_ENTRIES:
                raise ExtractionError("The file has too many parts.")
            total = sum(item.file_size for item in entries)
            packed = sum(item.compress_size for item in entries) or 1
            if total > MAX_UNPACKED_BYTES or (total > 100 * 1024**2 and total / packed > MAX_RATIO):
                raise ExtractionError("The file unpacks to an unreasonable size, so it was refused.")
            if any(item.flag_bits & 1 for item in entries):
                raise ExtractionError("The file is password-protected.")
            if expected.inside == "mimetype":
                with archive.open("mimetype") as source:
                    matches = source.read(200).decode("ascii", "replace").strip() == expected.mime
            else:
                matches = any(item.filename.startswith(expected.inside) for item in entries)
            if not matches:
                raise ExtractionError(
                    f"The content is not a {expected.label} file, although its name says so."
                )
            if expected.inside == "mimetype" and b"encryption-data" in (
                archive.read("META-INF/manifest.xml")
                if "META-INF/manifest.xml" in archive.namelist()
                else b""
            ):
                raise ExtractionError("The file is password-protected.")
    except (zipfile.BadZipFile, KeyError, NotImplementedError, RuntimeError) as exc:
        raise ExtractionError("The file is damaged.") from exc
