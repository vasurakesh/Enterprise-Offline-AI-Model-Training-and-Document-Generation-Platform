from pathlib import Path

from .blocks import ExtractionError

MAX_TEXT_BYTES = 50 * 1024**2


def read_text(path: Path) -> str:
    """Reads UTF-8, UTF-16 with its usual mark, or else the Windows encoding of Western Europe."""
    if path.stat().st_size > MAX_TEXT_BYTES:
        raise ExtractionError("Text files can be at most 50 MB.")
    data = path.read_bytes()
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", "replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", "replace")
