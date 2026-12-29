"""Exports models as tar packages and reads those packages back.

A package holds `manifest.json`, a `Modelfile`, and the weights. The manifest lists the SHA-256 of
every weight file. The tar is written as a stream, so no temporary copy of the weights is made.
"""

import asyncio
import hashlib
import io
import json
import re
import tarfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from django.conf import settings

from ai.ollama.modelfile import render_modelfile

from .models import LLMModel
from .registry import ModelOperationError, current_version

FORMAT = "offline-ai-platform/model-package"
FORMAT_VERSION = 1
CHUNK = 1024**2
MAX_MANIFEST_BYTES = 5 * 1024**2
_SAFE_MEMBER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,254}$")


@dataclass
class Entry:
    name: str
    path: Path | None = None
    data: bytes = b""

    @property
    def size(self):
        return self.path.stat().st_size if self.path else len(self.data)


def _json(value) -> bytes:
    return json.dumps(value, indent=2, ensure_ascii=False).encode()


def blob_path(sha256: str) -> Path:
    return settings.OLLAMA_MODELS_DIR / "blobs" / f"sha256-{sha256}"


def weights_available(model: LLMModel) -> bool:
    if model.kind != LLMModel.Kind.RUNTIME:
        return Path(model.storage_path).is_dir()
    digests = model.details.get("weights") or []
    if not digests or model.details.get("adapters"):
        return False
    try:
        return all(blob_path(digest).is_file() for digest in digests)
    except OSError:
        return False


def package_entries(model: LLMModel, include_weights: bool) -> list[Entry]:
    if include_weights and not weights_available(model):
        raise ModelOperationError(
            "The weight files can't be read. Mount Ollama's model folder (OLLAMA_MODELS_PATH in .env), "
            "or export the configuration only."
        )
    version = current_version(model)
    manifest = {
        "format": FORMAT,
        "format_version": FORMAT_VERSION,
        "exported_at": datetime.now(UTC).isoformat(),
        "name": model.name,
        "kind": model.kind,
        "description": model.description,
        "architecture": model.architecture,
        "parameter_size": model.parameter_size,
        "quantization": model.quantization,
        "context_length": model.context_length,
        "parent": model.parent.name if model.parent else None,
        "includes_weights": include_weights,
        "files": {},
    }
    files, extra = [], []
    if model.kind == LLMModel.Kind.RUNTIME:
        details = model.details
        digests = details.get("weights") or []
        names = ["model.gguf"] if len(digests) == 1 else [f"weights-{i}.gguf" for i in range(len(digests))]
        manifest["files"] = dict(zip(names, digests, strict=True))
        manifest["runtime"] = runtime = {
            "system": version.system_prompt if version else "",
            "parameters": version.parameters if version else {},
            "template": details.get("template", ""),
            "renderer": details.get("renderer", ""),
            "parser": details.get("parser", ""),
            "license": details.get("license", ""),
        }
        extra.append(
            Entry(
                "Modelfile",
                data=render_modelfile(
                    [f"./{name}" for name in names],
                    **{
                        key: runtime[key]
                        for key in ("system", "parameters", "template", "renderer", "parser")
                    },
                ).encode(),
            )
        )
        if include_weights:
            files = [Entry(name, blob_path(digest)) for name, digest in manifest["files"].items()]
    else:
        manifest["files"] = {item["name"]: item["sha256"] for item in model.details["files"]}
        if include_weights:
            files = [Entry(name, Path(model.storage_path) / name) for name in manifest["files"]]
    return [Entry("manifest.json", data=_json(manifest)), *extra, *files]


def _header(entry: Entry) -> bytes:
    info = tarfile.TarInfo(entry.name)
    info.size, info.mode, info.mtime = entry.size, 0o644, int(datetime.now(UTC).timestamp())
    return info.tobuf(tarfile.PAX_FORMAT)


def _padding(size: int) -> int:
    return -size % tarfile.BLOCKSIZE


def package_size(entries: list[Entry]) -> int:
    body = sum(len(_header(entry)) + entry.size + _padding(entry.size) for entry in entries)
    return body + 2 * tarfile.BLOCKSIZE


async def stream_package(entries: list[Entry]):
    """Async, because Django would load a synchronous iterator into memory under ASGI."""
    for entry in entries:
        size = entry.size
        yield _header(entry)
        if entry.path is None:
            yield entry.data
        else:
            with entry.path.open("rb") as source:
                left = size
                while left:
                    chunk = await asyncio.to_thread(source.read, min(CHUNK, left))
                    if not chunk:
                        raise OSError(f"{entry.path} became shorter while it was exported")
                    left -= len(chunk)
                    yield chunk
        yield b"\0" * _padding(size)
    yield b"\0" * (2 * tarfile.BLOCKSIZE)


# ---------------------------------------------------------------- import


def is_package(path: Path) -> bool:
    try:
        return tarfile.is_tarfile(path)
    except OSError:
        return False


def unpack(path: Path, target: Path, on_progress=lambda done, total: None) -> dict:
    """Extracts a package into `target` after checking every name and digest."""
    total, done = path.stat().st_size, 0
    try:
        with tarfile.open(path, "r:") as archive:
            first = archive.next()
            if first is None or first.name != "manifest.json" or first.size > MAX_MANIFEST_BYTES:
                raise ModelOperationError("This tar file was not exported by this platform.")
            manifest = _read_manifest(archive.extractfile(first).read())
            expected = dict(manifest["files"])
            while member := archive.next():
                if member.name == "Modelfile":
                    continue  # rebuilt from the manifest; kept in the package for use outside
                if not member.isreg() or member.name not in expected:
                    raise ModelOperationError(f"The package holds an unexpected entry: {member.name[:100]}")
                digest = hashlib.sha256()
                source = archive.extractfile(member)
                with (target / member.name).open("xb") as output:
                    while chunk := source.read(CHUNK):
                        digest.update(chunk)
                        output.write(chunk)
                        done += len(chunk)
                        on_progress(done, total)
                if digest.hexdigest() != expected.pop(member.name):
                    raise ModelOperationError(f"{member.name} does not match its checksum.")
    except (tarfile.TarError, EOFError) as exc:
        raise ModelOperationError("The package is truncated or damaged.") from exc
    if expected:
        raise ModelOperationError(
            "The package has no weights. Only a full export can be imported."
            if not manifest.get("includes_weights")
            else "The package is incomplete."
        )
    return manifest


def _read_manifest(raw: bytes) -> dict:
    try:
        manifest = json.load(io.BytesIO(raw))
        valid = (
            manifest["format"] == FORMAT
            and manifest["kind"] in LLMModel.Kind.values
            and isinstance(manifest["files"], dict)
            and all(
                _SAFE_MEMBER.match(name) and re.fullmatch(r"[0-9a-f]{64}", digest)
                for name, digest in manifest["files"].items()
            )
        )
    except (ValueError, KeyError, TypeError) as exc:
        raise ModelOperationError("The package manifest is damaged.") from exc
    if not valid or not manifest["files"]:
        raise ModelOperationError("The package manifest is damaged.")
    if manifest.get("format_version") != FORMAT_VERSION:
        raise ModelOperationError("The package was made by a different version of the platform.")
    return manifest
