"""Runs the embedding and reranking models with ONNX Runtime."""

import json
import os
from pathlib import Path

# The official builds of ONNX Runtime report to Microsoft unless this is set before the import.
os.environ["ORT_DISABLE_TELEMETRY"] = "1"

import numpy as np  # noqa: E402
import onnxruntime  # noqa: E402
from tokenizers import Tokenizer  # noqa: E402

MAX_TOKENS = 512


class _Model:
    def __init__(self, folder: Path, threads: int):
        self.spec = json.loads((folder / "spec.json").read_text(encoding="utf-8"))
        self.name = self.spec["name"]
        self.tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
        self.tokenizer.enable_truncation(MAX_TOKENS)
        self.tokenizer.enable_padding()
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = threads  # 0 uses every core
        options.log_severity_level = 3
        self.session = onnxruntime.InferenceSession(
            str(folder / "model.onnx"), options, providers=["CPUExecutionProvider"]
        )
        self.inputs = {item.name for item in self.session.get_inputs()}

    def run(self, texts: list) -> tuple[np.ndarray, np.ndarray]:
        """The model's first output, and the attention mask."""
        encodings = self.tokenizer.encode_batch(texts)
        values = {
            "input_ids": [item.ids for item in encodings],
            "attention_mask": [item.attention_mask for item in encodings],
            "token_type_ids": [item.type_ids for item in encodings],
        }
        arrays = {name: np.array(rows, np.int64) for name, rows in values.items() if name in self.inputs}
        return self.session.run(None, arrays)[0], arrays["attention_mask"]


class Embedder(_Model):
    def __init__(self, folder: Path, threads: int = 0):
        super().__init__(folder, threads)
        self.dimensions = self.spec["dimensions"]

    def encode(self, texts: list[str], kind: str) -> np.ndarray:
        """Unit vectors. `kind` is "query" or "passage": many models expect a different prefix for each."""
        prefix = self.spec.get(f"{kind}_prefix", "")
        hidden, mask = self.run([prefix + text for text in texts])
        if self.spec["pooling"] == "cls":
            vectors = hidden[:, 0]
        else:
            weights = mask[:, :, None].astype(hidden.dtype)
            vectors = (hidden * weights).sum(1) / np.maximum(weights.sum(1), 1)
        return vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-9)


class Reranker(_Model):
    def score(self, pairs: list[tuple[str, str]]) -> np.ndarray:
        """For each (question, passage), how likely the passage answers the question, from 0 to 1."""
        logits, _ = self.run(pairs)
        return 1 / (1 + np.exp(-logits.reshape(len(pairs), -1)[:, 0]))
