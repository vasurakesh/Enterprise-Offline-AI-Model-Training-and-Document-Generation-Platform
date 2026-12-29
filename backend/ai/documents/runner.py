"""Runs an extraction in a separate process, with limits on time and memory.

Uploaded files are untrusted and document libraries can crash or hang. A separate process keeps that away
from the worker, and it does not receive the worker's secrets.
"""

import json
import logging
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path

from .blocks import Extraction, ExtractionError

logger = logging.getLogger(__name__)
_KEEP = ("PATH", "LANG", "LC_ALL", "TESSDATA_PREFIX", "SYSTEMROOT")


def run_extraction(
    source: Path,
    key: str,
    output: Path,
    *,
    report: Callable[[int, str], None],
    languages: str = "eng",
    force_ocr: bool = False,
    timeout: int = 1800,
    memory_bytes: int = 4 * 1024**3,
    max_pages: int = 2000,
    work_root: Path | None = None,
) -> Extraction:
    """Extracts `source` into `output` and returns the content. Raises ExtractionError."""
    with tempfile.TemporaryDirectory(prefix="extract-", dir=work_root) as folder:
        work = Path(folder)
        # LibreOffice picks its reader by extension, and the stored name can be anything.
        copy = work / f"input.{key}"
        try:
            copy.symlink_to(source.resolve())
        except OSError:
            shutil.copyfile(source, copy)
        job = work / "job.json"
        job.write_text(
            json.dumps(
                {
                    "source": str(copy),
                    "output": str(output),
                    "work": folder,
                    "format": key,
                    "languages": languages,
                    "force_ocr": force_ocr,
                    "max_pages": max_pages,
                    "memory_bytes": memory_bytes,
                }
            )
        )
        environment = {name: os.environ[name] for name in _KEEP if name in os.environ}
        environment |= {"PYTHONIOENCODING": "utf-8", "TMPDIR": folder, "HOME": folder}
        with (work / "errors.txt").open("w+b") as errors:
            process = subprocess.Popen(  # noqa: S603
                [sys.executable, "-m", "ai.documents.extract", str(job)],
                cwd=Path(__file__).resolve().parents[2],
                stdout=subprocess.PIPE,
                stderr=errors,
                env=environment,
                start_new_session=True,
                text=True,
                encoding="utf-8",
            )
            expired = threading.Event()

            def stop():
                expired.set()
                _kill(process)

            timer = threading.Timer(timeout, stop)
            timer.start()
            try:
                message = {}
                for line in process.stdout:
                    message = json.loads(line)
                    if "progress" in message:
                        report(message["progress"], message["step"])
                process.wait()
            finally:
                timer.cancel()
                _kill(process)  # also ends a LibreOffice that outlived its parent
                process.wait()
                process.stdout.close()
            if expired.is_set():
                raise ExtractionError(f"Reading the document took longer than {timeout // 60} minutes.")
            if "error" in message:
                raise ExtractionError(message["error"])
            if not message.get("done"):
                errors.seek(max(0, errors.seek(0, os.SEEK_END) - 4000))
                logger.error(
                    "Extraction ended with code %s: %s",
                    process.returncode,
                    errors.read().decode("utf-8", "replace"),
                )
                raise ExtractionError("The document could not be read. It may be damaged.")
    return Extraction.model_validate_json((output / "content.json").read_text(encoding="utf-8"))


def _kill(process):
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
