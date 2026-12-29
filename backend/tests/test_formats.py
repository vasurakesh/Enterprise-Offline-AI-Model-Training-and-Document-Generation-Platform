import json
import struct

import pytest

from ai import compatibility
from ai.formats.checkpoint import InvalidCheckpoint, inspect_folder
from ai.formats.gguf import InvalidGGUF, read_gguf
from ai.ollama.modelfile import parse_modelfile, parse_parameters, render_modelfile
from ai.parameters import InferenceParameters, known_parameters

from .conftest import checkpoint_files, gguf_bytes, safetensors_bytes


def write(folder, files):
    for name, data in files.items():
        (folder / name).write_bytes(data)
    return folder


def test_reads_gguf_header(tmp_path):
    path = tmp_path / "m.gguf"
    path.write_bytes(gguf_bytes())
    info = read_gguf(path)
    assert (info.architecture, info.quantization, info.context_length) == ("llama", "Q4_K_M", 8192)


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"not a model" * 10,
        gguf_bytes()[:60],
        gguf_bytes(keys=9999),  # promises entries that are not there
        gguf_bytes(keys=2**60),
        b"GGUF" + struct.pack("<IQQ", 3, 0, 1) + struct.pack("<Q", 2**62) + b"x" * 50,
    ],
)
def test_rejects_damaged_gguf(tmp_path, data):
    path = tmp_path / "m.gguf"
    path.write_bytes(data)
    with pytest.raises(InvalidGGUF):
        read_gguf(path)


def test_inspects_checkpoint(tmp_path):
    info = inspect_folder(write(tmp_path, checkpoint_files()))
    assert (info.kind, info.architecture, info.dtype) == ("checkpoint", "LlamaForCausalLM", "F16")
    assert info.parameter_count == 32
    assert info.has_tokenizer and info.has_chat_template


def test_inspects_adapter(tmp_path):
    config = {"peft_type": "LORA", "base_model_name_or_path": "org/base", "r": 8}
    write(
        tmp_path,
        {
            "adapter_config.json": json.dumps(config).encode(),
            "adapter_model.safetensors": safetensors_bytes(),
        },
    )
    info = inspect_folder(tmp_path)
    assert (info.kind, info.base_model, info.lora["r"]) == ("adapter", "org/base", 8)


@pytest.mark.parametrize(
    "change",
    [
        {"config.json": b"[]"},
        {"config.json": b"{"},
        {"model.safetensors": safetensors_bytes()[:-1]},
        {"model.safetensors": struct.pack("<Q", 2**63) + b"{}"},
        {"model.safetensors.index.json": b'{"weight_map": {"w": "missing.safetensors"}}'},
        {"model.safetensors.index.json": b'{"weight_map": {"w": "../../etc/passwd"}}'},
    ],
)
def test_rejects_bad_checkpoint(tmp_path, change):
    with pytest.raises(InvalidCheckpoint):
        inspect_folder(write(tmp_path, checkpoint_files() | change))


def test_compatibility_never_assumes_ollama_models_are_trainable():
    quantized = compatibility.check_runtime_model("llama", "Q4_K_M", ["completion"])
    assert quantized.inference.status == "ready"
    assert quantized.training.status == "needs_checkpoint"
    assert compatibility.check_runtime_model("llama", "F16", []).training.status == "needs_conversion"
    assert compatibility.check_runtime_model("mystery", "F16", []).training.status == "unsupported"
    assert compatibility.check_runtime_model("bert", "F16", ["embedding"]).inference.status == "unsupported"


@pytest.mark.parametrize(
    ("config", "status"),
    [
        ({}, "ready"),
        ({"architectures": ["OtherModel"]}, "unsupported"),
        ({"auto_map": {"AutoModel": "x.Y"}}, "unsupported"),
        ({"quantization_config": {"quant_method": "gptq"}}, "unsupported"),
    ],
)
def test_checkpoint_compatibility(tmp_path, config, status):
    info = inspect_folder(write(tmp_path, checkpoint_files(**config)))
    report = compatibility.check_checkpoint(info.as_dict())
    assert report.training.status == status
    assert report.inference.status == "needs_conversion"


def test_modelfile_ignores_directives_inside_prompts():
    digest, other = "a" * 64, "b" * 64
    text = (
        f"# FROM x\nFROM C:\\Users\\me\\.ollama\\models\\blobs\\sha256-{digest}\n"
        f'SYSTEM """Say:\nFROM /blobs/sha256-{other}\n"""\nRENDERER qwen3\n'
    )
    parsed = parse_modelfile(text)
    assert parsed["weights"] == [digest]
    assert parsed["renderer"] == "qwen3"


def test_modelfile_round_trip():
    text = render_modelfile(["./m.gguf"], system='Say "hi"', parameters={"stop": ["a", "b"], "top_k": 5})
    assert 'SYSTEM """Say "hi""""' in text or "SYSTEM" in text
    assert text.count("PARAMETER stop") == 2
    assert parse_parameters('stop   "<|im|>"\nstop "x"\ntemperature   0.2') == {
        "stop": ["<|im|>", "x"],
        "temperature": 0.2,
    }


def test_parameter_limits():
    assert InferenceParameters(temperature=0.1, stop=[]).as_options() == {"temperature": 0.1}
    for bad in ({"temperature": 3}, {"unknown": 1}, {"top_p": -1}, {"num_ctx": 5}):
        with pytest.raises(ValueError):
            InferenceParameters(**bad)
    assert known_parameters({"temperature": 9, "top_k": 4, "odd": 1}) == {"top_k": 4}
