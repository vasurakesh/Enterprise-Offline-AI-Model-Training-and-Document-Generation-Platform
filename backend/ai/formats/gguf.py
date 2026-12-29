"""Reads GGUF headers without loading weights.

Uploaded files are untrusted, so every length is checked before anything is read.
Format: https://github.com/ggml-org/ggml/blob/master/docs/gguf.md
"""

import os
import struct
from dataclasses import dataclass
from pathlib import Path

MAX_KEYS = 10_000
MAX_KEY_BYTES = 65_535
MAX_KEPT_STRING = 4 * 1024**2
MAX_ARRAY_ITEMS = 20_000_000

_SCALARS = {0: "B", 1: "b", 2: "H", 3: "h", 4: "I", 5: "i", 6: "f", 7: "?", 10: "Q", 11: "q", 12: "d"}
_STRING, _ARRAY = 8, 9

FILE_TYPES = {
    0: "F32", 1: "F16", 2: "Q4_0", 3: "Q4_1", 7: "Q8_0", 8: "Q5_0", 9: "Q5_1", 10: "Q2_K", 11: "Q3_K_S",
    12: "Q3_K_M", 13: "Q3_K_L", 14: "Q4_K_S", 15: "Q4_K_M", 16: "Q5_K_S", 17: "Q5_K_M", 18: "Q6_K",
    19: "IQ2_XXS", 20: "IQ2_XS", 21: "Q2_K_S", 22: "IQ3_XS", 23: "IQ3_XXS", 24: "IQ1_S", 25: "IQ4_NL",
    26: "IQ3_S", 27: "IQ3_M", 28: "IQ2_S", 29: "IQ2_M", 30: "IQ4_XS", 31: "IQ1_M", 32: "BF16",
}  # fmt: skip


class InvalidGGUF(ValueError):
    pass


@dataclass(frozen=True)
class GGUFInfo:
    architecture: str
    kind: str  # "model", "adapter", "projector", ...
    quantization: str
    context_length: int | None
    parameter_count: int | None
    split_count: int
    tensor_count: int


class _Reader:
    def __init__(self, stream, size: int):
        self.stream, self.left = stream, size

    def _claim(self, count: int):
        if count > self.left:
            raise InvalidGGUF("The GGUF file is truncated or damaged.")
        self.left -= count

    def read(self, count: int) -> bytes:
        self._claim(count)
        data = self.stream.read(count)
        if len(data) != count:
            raise InvalidGGUF("The GGUF file is truncated or damaged.")
        return data

    def skip(self, count: int):
        self._claim(count)
        self.stream.seek(count, os.SEEK_CUR)

    def number(self, code: str):
        return struct.unpack("<" + code, self.read(struct.calcsize("<" + code)))[0]

    def value(self, kind: int):
        if kind in _SCALARS:
            return self.number(_SCALARS[kind])
        if kind == _STRING:
            length = self.number("Q")
            if length > MAX_KEPT_STRING:
                self.skip(length)
                return None
            return self.read(length).decode("utf-8", "replace")
        if kind == _ARRAY:
            self._skip_array()
            return None
        raise InvalidGGUF(f"The GGUF file uses an unknown value type ({kind}).")

    def _skip_array(self):
        kind, count = self.number("I"), self.number("Q")
        if count > MAX_ARRAY_ITEMS:
            raise InvalidGGUF("The GGUF header holds an unreasonably long list.")
        if kind in _SCALARS:
            self.skip(struct.calcsize("<" + _SCALARS[kind]) * count)
        elif kind == _STRING:
            for _ in range(count):
                self.skip(self.number("Q"))
        else:
            raise InvalidGGUF("The GGUF header holds a nested list, which is not supported.")


def read_gguf(path: Path) -> GGUFInfo:
    with path.open("rb") as stream:
        reader = _Reader(stream, path.stat().st_size)
        if reader.left < 24 or reader.read(4) != b"GGUF":
            raise InvalidGGUF("This is not a GGUF file.")
        version = reader.number("I")
        if version not in (2, 3):
            raise InvalidGGUF(f"GGUF version {version} is not supported.")
        tensors, keys = reader.number("Q"), reader.number("Q")
        if keys > MAX_KEYS:
            raise InvalidGGUF("The GGUF header holds too many entries.")
        meta = {}
        for _ in range(keys):
            length = reader.number("Q")
            if length > MAX_KEY_BYTES:
                raise InvalidGGUF("The GGUF header holds an invalid key.")
            key = reader.read(length).decode("utf-8", "replace")
            meta[key] = reader.value(reader.number("I"))

    architecture = meta.get("general.architecture")
    if not isinstance(architecture, str) or not architecture:
        raise InvalidGGUF("The GGUF file does not name its architecture.")
    if architecture == "clip":
        kind = "projector"
    else:
        kind = meta.get("general.type") or "model"
    file_type = meta.get("general.file_type")
    return GGUFInfo(
        architecture=architecture,
        kind=kind,
        quantization=FILE_TYPES.get(file_type, "" if file_type is None else f"type {file_type}"),
        context_length=meta.get(f"{architecture}.context_length"),
        parameter_count=meta.get("general.parameter_count"),
        split_count=meta.get("split.count") or 1,
        tensor_count=tensors,
    )
