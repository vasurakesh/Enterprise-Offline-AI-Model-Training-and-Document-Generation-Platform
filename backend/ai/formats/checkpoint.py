"""Inspects Hugging Face model folders and PEFT adapters.

Only JSON and safetensors files are read. Pickle-based weights (.bin, .pt) can run code when
they are loaded, so they are refused.
"""

import json
import re
import struct
from dataclasses import asdict, dataclass, field
from pathlib import Path

MAX_JSON_BYTES = 100 * 1024**2
UNSAFE_SUFFIXES = {".bin", ".pt", ".pth", ".pkl", ".pickle", ".ckpt"}
# Everything a checkpoint needs. Other files, Python code above all, are not imported.
ALLOWED_SUFFIXES = {".json", ".safetensors", ".txt", ".model", ".md", ".jinja", ".tiktoken"}
ALLOWED_NAMES = {"LICENSE", "NOTICE", "USE_POLICY"}
TOKENIZER_FILES = ("tokenizer.json", "tokenizer.model", "vocab.json", "tekken.json")
_DTYPE_BYTES = {
    "BOOL": 1, "U8": 1, "I8": 1, "F8_E4M3": 1, "F8_E5M2": 1, "I16": 2, "U16": 2, "F16": 2, "BF16": 2,
    "I32": 4, "U32": 4, "F32": 4, "F64": 8, "I64": 8, "U64": 8,
}  # fmt: skip


class InvalidCheckpoint(ValueError):
    pass


@dataclass
class CheckpointInfo:
    kind: str  # "checkpoint" or "adapter"
    architecture: str = ""
    model_type: str = ""
    dtype: str = ""
    context_length: int | None = None
    parameter_count: int = 0
    has_tokenizer: bool = False
    has_chat_template: bool = False
    needs_custom_code: bool = False
    quantization_method: str = ""
    base_model: str = ""  # adapters: the base model named by the author
    lora: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return asdict(self)


def is_allowed(name: str) -> bool:
    return Path(name).suffix.lower() in ALLOWED_SUFFIXES or name in ALLOWED_NAMES


def _load_json(path: Path) -> dict:
    if path.stat().st_size > MAX_JSON_BYTES:
        raise InvalidCheckpoint(f"{path.name} is too large.")
    try:
        data = json.loads(path.read_bytes())
    except (ValueError, RecursionError) as exc:
        raise InvalidCheckpoint(f"{path.name} is not valid JSON.") from exc
    if not isinstance(data, dict):
        raise InvalidCheckpoint(f"{path.name} does not hold a JSON object.")
    return data


def read_safetensors(path: Path) -> tuple[int, str]:
    """Checks the header against the file size. Returns the parameter count and the main dtype."""
    size = path.stat().st_size
    damaged = InvalidCheckpoint(f"{path.name} is truncated or damaged.")
    with path.open("rb") as stream:
        prefix = stream.read(8)
        if len(prefix) != 8:
            raise damaged
        length = struct.unpack("<Q", prefix)[0]
        if length > min(MAX_JSON_BYTES, size - 8):
            raise damaged
        try:
            header = json.loads(stream.read(length))
            tensors = [value for key, value in header.items() if key != "__metadata__"]
            end = max((tensor["data_offsets"][1] for tensor in tensors), default=0)
            per_dtype: dict[str, int] = {}
            for tensor in tensors:
                start, stop = tensor["data_offsets"]
                width = _DTYPE_BYTES.get(tensor["dtype"], 1)
                per_dtype[tensor["dtype"]] = per_dtype.get(tensor["dtype"], 0) + (stop - start) // width
        except (ValueError, KeyError, TypeError, AttributeError, IndexError, RecursionError) as exc:
            raise damaged from exc
    if 8 + length + end != size:
        raise damaged
    return sum(per_dtype.values()), max(per_dtype, key=per_dtype.get, default="")


def _weights(folder: Path, index_name: str, single_name: str) -> list[Path]:
    index = folder / index_name
    if index.is_file():
        weight_map = _load_json(index).get("weight_map")
        if not isinstance(weight_map, dict) or not weight_map:
            raise InvalidCheckpoint(f"{index_name} does not list any weights.")
        names = {str(name) for name in weight_map.values()}
        if any(Path(name).name != name for name in names):
            raise InvalidCheckpoint(f"{index_name} points outside the model folder.")
        if missing := sorted(name for name in names if not (folder / name).is_file()):
            raise InvalidCheckpoint(f"Weight files are missing: {', '.join(missing[:5])}")
        return [folder / name for name in sorted(names)]
    if (folder / single_name).is_file():
        return [folder / single_name]
    if any(re.match(r"model-\d+-of-\d+\.safetensors$", item.name) for item in folder.iterdir()):
        raise InvalidCheckpoint(f"The weights are split, but {index_name} is missing.")
    raise InvalidCheckpoint(f"No {single_name} found. Only safetensors weights are accepted.")


def _count(files: list[Path]) -> tuple[int, str]:
    results = [read_safetensors(path) for path in files]
    return sum(count for count, _ in results), results[0][1]


def inspect_folder(folder: Path) -> CheckpointInfo:
    if (folder / "adapter_config.json").is_file():
        return _inspect_adapter(folder)
    if (folder / "config.json").is_file():
        return _inspect_model(folder)
    raise InvalidCheckpoint("The folder needs a config.json (model) or an adapter_config.json (adapter).")


def _inspect_adapter(folder: Path) -> CheckpointInfo:
    config = _load_json(folder / "adapter_config.json")
    if config.get("peft_type") != "LORA":
        raise InvalidCheckpoint("Only LoRA adapters are supported.")
    count, dtype = _count(
        _weights(folder, "adapter_model.safetensors.index.json", "adapter_model.safetensors")
    )
    return CheckpointInfo(
        kind="adapter",
        dtype=dtype,
        parameter_count=count,
        base_model=str(config.get("base_model_name_or_path") or ""),
        lora={key: config.get(key) for key in ("r", "lora_alpha", "lora_dropout", "target_modules")},
    )


def _inspect_model(folder: Path) -> CheckpointInfo:
    config = _load_json(folder / "config.json")
    count, dtype = _count(_weights(folder, "model.safetensors.index.json", "model.safetensors"))
    # Multimodal configs keep the language model's settings one level down.
    text_config = config["text_config"] if isinstance(config.get("text_config"), dict) else config
    context = text_config.get("max_position_embeddings")
    architectures = config.get("architectures")
    quantization = config.get("quantization_config")
    has_template = (folder / "chat_template.jinja").is_file() or (folder / "chat_template.json").is_file()
    if not has_template and (folder / "tokenizer_config.json").is_file():
        has_template = bool(_load_json(folder / "tokenizer_config.json").get("chat_template"))
    return CheckpointInfo(
        kind="checkpoint",
        architecture=str(architectures[0]) if isinstance(architectures, list) and architectures else "",
        model_type=str(config.get("model_type") or ""),
        dtype=dtype,
        context_length=context if isinstance(context, int) else None,
        parameter_count=count,
        has_tokenizer=any((folder / name).is_file() for name in TOKENIZER_FILES),
        has_chat_template=has_template,
        needs_custom_code=bool(config.get("auto_map")),
        quantization_method=str(quantization.get("quant_method") or "unknown")
        if isinstance(quantization, dict)
        else "",
    )
