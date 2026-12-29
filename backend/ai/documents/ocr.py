"""Text recognition with the local Tesseract program."""

import csv
import io
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from statistics import median

from .blocks import ExtractionError


@dataclass
class OcrLine:
    text: str
    paragraph: tuple[int, int]
    height: int
    words: int


@dataclass
class OcrPage:
    lines: list[OcrLine]
    confidence: float | None  # 0 to 100, averaged over words

    @property
    def word_count(self):
        return sum(line.words for line in self.lines)


def recognize(image: Path, languages: str, timeout: int = 180) -> OcrPage:
    if not re.fullmatch(r"[A-Za-z_]+(\+[A-Za-z_]+)*", languages):
        raise ExtractionError("The OCR language setting is not valid.")
    command = ["tesseract", str(image), "stdout", "-l", languages, "--psm", "1", "tsv"]
    try:
        # One thread per page: several documents are processed at the same time.
        done = subprocess.run(  # noqa: S603
            command, capture_output=True, timeout=timeout, env=os.environ | {"OMP_THREAD_LIMIT": "1"}
        )
    except FileNotFoundError as exc:
        raise ExtractionError("Text recognition is not installed on this server.") from exc
    except subprocess.TimeoutExpired:
        return OcrPage([], None)
    if done.returncode:
        message = done.stderr.decode("utf-8", "replace")
        if "loading language" in message or "load any languages" in message:
            raise ExtractionError(f"The OCR language '{languages}' is not installed on this server.")
        return OcrPage([], None)
    return parse(done.stdout.decode("utf-8", "replace"))


def parse(tsv: str) -> OcrPage:
    lines: dict[tuple, list[dict]] = {}
    scores = []
    for row in csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE):
        text = (row.get("text") or "").strip()
        confidence = float(row.get("conf") or -1)
        if row.get("level") != "5" or not text or confidence < 0:
            continue
        scores.append(confidence)
        lines.setdefault((int(row["block_num"]), int(row["par_num"]), int(row["line_num"])), []).append(row)
    found = [
        OcrLine(
            text=" ".join(word["text"].strip() for word in words),
            paragraph=(block, paragraph),
            height=int(median(int(word["height"]) for word in words)),
            words=len(words),
        )
        for (block, paragraph, _), words in lines.items()
    ]
    return OcrPage(found, sum(scores) / len(scores) if scores else None)
