"""Turns uploaded or mounted files into registered models."""

import hashlib
import shutil
import tempfile
from pathlib import Path

from django.conf import settings
from django.db import transaction

from ai.formats.checkpoint import (
    ALLOWED_SUFFIXES,
    UNSAFE_SUFFIXES,
    InvalidCheckpoint,
    inspect_folder,
    is_allowed,
)
from ai.formats.gguf import InvalidGGUF, read_gguf
from ai.parameters import known_parameters

from . import packaging, registry
from .models import LLMModel, ModelJob, Upload
from .registry import ModelOperationError


def human_count(count: int | None) -> str:
    for size, unit in ((10**9, "B"), (10**6, "M"), (10**3, "K")):
        if count and count >= size:
            return f"{count / size:.1f}{unit}"
    return str(count or "")


# ---------------------------------------------------------------- the import folder


def resolve_server_path(relative: str) -> Path:
    """Resolves a path inside the import folder. Links that lead outside are refused."""
    root = settings.MODEL_IMPORT_DIR.resolve()
    path = (root / relative).resolve()
    if path == root or not path.is_relative_to(root) or not path.exists():
        raise ModelOperationError("That path is not in the import folder.")
    return path


def list_server_files() -> list[dict]:
    """Importable items in the import folder, up to two levels deep."""
    root = settings.MODEL_IMPORT_DIR
    if not root.is_dir():
        return []
    found = []

    def visit(folder: Path, depth: int):
        for item in sorted(folder.iterdir()):
            if item.is_symlink() or item.name.startswith("."):
                continue
            relative = item.relative_to(root).as_posix()
            if item.is_dir():
                if (item / "config.json").is_file() or (item / "adapter_config.json").is_file():
                    size = sum(child.stat().st_size for child in item.iterdir() if child.is_file())
                    found.append({"path": relative, "type": "folder", "size": size})
                elif depth < 2:
                    visit(item, depth + 1)
            elif item.suffix.lower() in (".gguf", ".tar"):
                found.append({"path": relative, "type": item.suffix[1:].lower(), "size": item.stat().st_size})

    visit(root, 0)
    return found


# ---------------------------------------------------------------- the import itself


class Importer:
    """Runs one import job. `report(progress, step)` is called as the work advances."""

    def __init__(self, job: ModelJob, report):
        self.job, self.report = job, report
        self.user = job.created_by

    def run(self) -> LLMModel:
        try:
            return self._run()
        except (InvalidGGUF, InvalidCheckpoint) as exc:
            raise ModelOperationError(str(exc)) from exc

    def _run(self) -> LLMModel:
        if "server_path" in self.job.source:
            path = resolve_server_path(self.job.source["server_path"])
            if path.is_dir():
                return self._import_folder({item.name: item for item in path.iterdir() if item.is_file()})
            return self._import_file(path, path.name)

        ids = self.job.source["uploads"]
        uploads = list(Upload.objects.filter(pk__in=ids, user=self.user))
        if len(uploads) != len(ids) or not all(item.is_complete and item.path.is_file() for item in uploads):
            raise ModelOperationError("The uploaded files are no longer available. Upload them again.")
        if len(uploads) == 1:
            model = self._import_file(uploads[0].path, uploads[0].filename)
        else:
            names = [item.filename for item in uploads]
            if len(set(names)) != len(names):
                raise ModelOperationError("Two files have the same name. Upload one model folder at a time.")
            model = self._import_folder({item.filename: item.path for item in uploads})
        for item in uploads:
            item.path.unlink(missing_ok=True)
            item.delete()
        return model

    def _hash(self, path: Path, start: int, end: int) -> str:
        size, done, digest = path.stat().st_size or 1, 0, hashlib.sha256()
        with path.open("rb") as source:
            while chunk := source.read(4 * 1024**2):
                digest.update(chunk)
                done += len(chunk)
                self.report(start + (end - start) * done // size, "Calculating the checksum")
        return digest.hexdigest()

    def _import_file(self, path: Path, filename: str) -> LLMModel:
        suffix = Path(filename).suffix.lower()
        if suffix == ".gguf":
            return self._import_gguf({"model.gguf": path})
        if suffix == ".tar":
            return self._import_package(path)
        if suffix in UNSAFE_SUFFIXES:
            raise ModelOperationError("Pickle-based weights can run code, so they are not accepted.")
        raise ModelOperationError(
            "Import a .gguf file, a model package (.tar), or all files of a Hugging Face model folder."
        )

    def _import_gguf(self, files: dict[str, Path], digests=None, runtime=None) -> LLMModel:
        name = registry.check_name(self.job.name)
        registry.ensure_name_free(name)
        models = 0
        for path in files.values():
            info = read_gguf(path)
            if info.kind == "adapter":
                raise ModelOperationError("This GGUF file is a LoRA adapter. Import a complete model.")
            if info.split_count > 1 and runtime is None:
                raise ModelOperationError("This is one part of a split GGUF model. Merge the parts first.")
            models += info.kind == "model"
        if not models:
            raise ModelOperationError("This GGUF file does not hold a language model.")

        client = registry.client()
        digests = digests or {key: self._hash(path, 0, 40) for key, path in files.items()}
        for key, path in files.items():
            size = path.stat().st_size or 1
            client.push_blob(
                path,
                digests[key],
                lambda sent, size=size: self.report(40 + 50 * sent // size, "Copying the weights to Ollama"),
            )
        self.report(90, "Creating the model in Ollama")
        runtime = runtime or {}
        client.create(
            name,
            on_status=lambda status: self.report(92, f"Ollama: {status}"[:200]),
            files={key: f"sha256:{digest}" for key, digest in digests.items()},
            system=runtime.get("system"),
            parameters=known_parameters(runtime.get("parameters") or {}),
            template=runtime.get("template"),
            renderer=runtime.get("renderer"),
            parser=runtime.get("parser"),
            license=runtime.get("license"),
        )
        return registry.register_runtime(
            name,
            origin=LLMModel.Origin.IMPORTED,
            description=self.job.description,
            user=self.user,
            note="Imported",
        )

    def _import_package(self, path: Path) -> LLMModel:
        settings.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=settings.UPLOAD_DIR, prefix="unpack-") as folder:
            target = Path(folder)
            self._require_space(path.stat().st_size)
            manifest = packaging.unpack(
                path,
                target,
                lambda done, total: self.report(40 * done // total, "Unpacking and checking files"),
            )
            files = {name: target / name for name in manifest["files"]}
            if manifest["kind"] == LLMModel.Kind.RUNTIME:
                runtime = manifest.get("runtime")
                if not isinstance(runtime, dict):
                    raise ModelOperationError("The package manifest is damaged.")
                return self._import_gguf(files, digests=manifest["files"], runtime=runtime)
            return self._import_folder(files)

    @staticmethod
    def _require_space(needed: int):
        if shutil.disk_usage(settings.DATA_DIR).free < needed + settings.MIN_FREE_DISK_BYTES:
            raise ModelOperationError("There is not enough free disk space.")

    def _import_folder(self, files: dict[str, Path]) -> LLMModel:
        """Copies a Hugging Face model or adapter into the checkpoint store."""
        name = registry.check_name(self.job.name)
        if any(Path(item).suffix.lower() in UNSAFE_SUFFIXES for item in files) and not any(
            item.endswith(".safetensors") for item in files
        ):
            raise ModelOperationError(
                "The folder only has pickle-based weights, which can run code. Use safetensors weights."
            )
        accepted = {item: path for item, path in files.items() if is_allowed(item)}
        if not accepted:
            raise ModelOperationError(
                f"No model files found. Accepted: {', '.join(sorted(ALLOWED_SUFFIXES))}"
            )
        total = sum(path.stat().st_size for path in accepted.values()) or 1
        self._require_space(total)
        settings.CHECKPOINT_DIR.mkdir(parents=True, exist_ok=True)
        folder = Path(tempfile.mkdtemp(dir=settings.CHECKPOINT_DIR, prefix="model-"))
        try:
            manifest, done = [], 0
            for item, path in sorted(accepted.items()):
                digest = hashlib.sha256()
                with path.open("rb") as source, (folder / item).open("xb") as output:
                    while chunk := source.read(4 * 1024**2):
                        digest.update(chunk)
                        output.write(chunk)
                        done += len(chunk)
                        self.report(90 * done // total, "Copying and checking files")
                manifest.append({"name": item, "size": path.stat().st_size, "sha256": digest.hexdigest()})
            self.report(92, "Reading the model configuration")
            return self._register_folder(name, folder, manifest, total)
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise

    @transaction.atomic
    def _register_folder(self, name, folder, manifest, total) -> LLMModel:
        info = inspect_folder(folder)
        registry.ensure_name_free(name, info.kind)
        return LLMModel.objects.create(
            name=name,
            kind=info.kind,
            origin=LLMModel.Origin.IMPORTED,
            description=self.job.description,
            architecture=info.architecture[:80],
            parameter_size=human_count(info.parameter_count),
            quantization=info.dtype[:20],
            context_length=info.context_length,
            size_bytes=total,
            details={"format": "safetensors", "checkpoint": info.as_dict(), "files": manifest},
            storage_path=str(folder),
            owns_files=True,
            created_by=self.user,
        )
