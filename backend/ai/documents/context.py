"""What every extractor receives."""

from dataclasses import dataclass, field
from pathlib import Path

from .blocks import Block, Extraction

MIN_IMAGE_PIXELS = 100  # smaller pictures are icons, lines and bullets
MAX_IMAGES = 200


@dataclass
class Context:
    source: Path  # the original, with its real extension
    output: Path  # receives pages/ and images/
    work: Path  # temporary files
    languages: str = "eng"
    force_ocr: bool = False
    max_pages: int = 2000
    max_preview_pages: int = 500
    result: Extraction = field(default_factory=Extraction)
    _images: dict[bytes, str] = field(default_factory=dict)

    def report(self, progress: int, step: str):
        """Replaced by the process that runs the extraction."""

    def add(self, *blocks: Block):
        self.result.blocks.extend(blocks)

    def add_image(self, data: bytes, *, page: int | None = None, caption: str = ""):
        """Stores a picture and the text in it. Repeated pictures, such as logos, are kept once."""
        import hashlib

        import pymupdf

        from . import ocr

        digest = hashlib.sha256(data).digest()
        if digest in self._images:
            return
        if len(self._images) >= MAX_IMAGES:
            self.result.warn(f"Only the first {MAX_IMAGES} images were kept.")
            return
        try:
            picture = pymupdf.Pixmap(data)
            if min(picture.width, picture.height) < MIN_IMAGE_PIXELS or picture.width * picture.height > 80e6:
                return
            if picture.colorspace is None or picture.colorspace.n > 3:
                picture = pymupdf.Pixmap(pymupdf.csRGB, picture)
            name = f"{len(self._images) + 1:04d}.png"
            folder = self.output / "images"
            folder.mkdir(exist_ok=True)
            picture.save(folder / name)
        except Exception:  # a drawing in a vector format, or a damaged picture
            return
        self._images[digest] = name
        text = caption
        if picture.width >= 300:
            found = ocr.recognize(folder / name, self.languages, timeout=60)
            if found.word_count >= 3 and (found.confidence or 0) >= 60:
                text = "\n".join([caption, *(line.text for line in found.lines)]).strip()
        self.add(Block(kind="image", image=name, text=text, page=page, ocr=text != caption))
