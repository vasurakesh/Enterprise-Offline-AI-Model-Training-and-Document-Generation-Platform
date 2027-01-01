"""Downloads a preset of models while the image is built, and checks every file. Never runs later.

python -m ai.retrieval.fetch english /models
"""

import hashlib
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from .catalog import PRESETS, Source

ATTEMPTS = 8


def download(url: str, target: Path, sha256: str):
    for attempt in range(ATTEMPTS):
        try:
            digest = hashlib.sha256()
            with urllib.request.urlopen(url, timeout=60) as response, target.open("wb") as output:  # noqa: S310
                while block := response.read(1024**2):
                    digest.update(block)
                    output.write(block)
        except OSError as exc:  # includes HTTP errors and broken connections
            temporary = not isinstance(exc, urllib.error.HTTPError) or exc.code == 429 or exc.code >= 500
            if not temporary or attempt == ATTEMPTS - 1:
                raise SystemExit(f"Could not download {url}: {exc}") from exc
            time.sleep(min(60, 3 * 2**attempt))
            continue
        if digest.hexdigest() != sha256:
            raise SystemExit(f"{url} is not the expected file: its SHA-256 is {digest.hexdigest()}.")
        return


def fetch(source: Source, folder: Path):
    folder.mkdir(parents=True, exist_ok=True)
    base = f"https://huggingface.co/{source.repository}/resolve/{source.revision}"
    print(f"{source.name} ({source.licence})", flush=True)
    download(f"{base}/onnx/model.onnx", folder / "model.onnx", source.model_sha256)
    download(f"{base}/tokenizer.json", folder / "tokenizer.json", source.tokenizer_sha256)
    spec = {"name": source.name, "licence": source.licence, **source.spec}
    (folder / "spec.json").write_text(json.dumps(spec, indent=2))


if __name__ == "__main__":
    preset, target = sys.argv[1:]
    if preset not in PRESETS:
        raise SystemExit(f"Unknown preset '{preset}'. Choose one of: {', '.join(PRESETS)}.")
    for role, source in PRESETS[preset].items():
        fetch(source, Path(target) / role)
