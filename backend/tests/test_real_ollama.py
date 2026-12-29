"""Runs against a real Ollama server. Set OLLAMA_TEST_URL and OLLAMA_TEST_GGUF to enable.
Set OLLAMA_TEST_MODELS_DIR to that server's model folder to include the export round trip."""

import os
import uuid
from pathlib import Path

import pytest
from asgiref.sync import async_to_sync

from ai.ollama import OllamaClient
from ai.parameters import InferenceParameters
from apps.accounts.models import User
from apps.model_registry import packaging, registry
from apps.model_registry.importing import Importer
from apps.model_registry.models import ModelJob

URL, GGUF = os.environ.get("OLLAMA_TEST_URL"), os.environ.get("OLLAMA_TEST_GGUF")
pytestmark = [
    pytest.mark.ollama,
    pytest.mark.skipif(not (URL and GGUF), reason="OLLAMA_TEST_URL and OLLAMA_TEST_GGUF are not set"),
]


async def _collect(iterator):
    return [item async for item in iterator]


def _import(path, name, user):
    settings_dir = path.parent
    job = ModelJob(
        name=name, source={"server_path": path.relative_to(settings_dir).as_posix()}, created_by=user
    )
    return Importer(job, lambda *_: None).run()


def test_full_lifecycle(make_user, settings, tmp_path):
    settings.OLLAMA_BASE_URL = URL
    make_user("ai_admin")
    user = User.objects.get()
    tag = uuid.uuid4().hex[:8]
    names = [f"eap-test-{tag}:{part}" for part in ("base", "clone", "custom", "again")]
    settings.MODEL_IMPORT_DIR = Path(GGUF).parent
    try:
        base = _import(Path(GGUF), names[0], user)
        assert base.architecture and base.context_length and base.quantization
        assert registry.compatibility_report(base)["inference"]["status"] == "ready"
        registry.clone(base, names[1], user=user)
        custom = registry.customize(
            base,
            names[2],
            system_prompt='Write "formal" letters.\nFROM nowhere',
            parameters={"temperature": 0.2, "stop": ["<x>", "<y>"], "num_ctx": 2048},
            user=user,
        )
        version = registry.current_version(custom)
        assert version.system_prompt == 'Write "formal" letters.\nFROM nowhere'
        assert version.parameters == {"temperature": 0.2, "stop": ["<x>", "<y>"], "num_ctx": 2048}
        # Every parameter the platform offers must be accepted by Ollama.
        options = {name: 1 for name in InferenceParameters.model_fields if name not in ("stop", "num_ctx")}
        events = async_to_sync(_collect)(
            OllamaClient(URL, timeout=120).chat_stream(
                custom.name,
                [{"role": "user", "content": "Say hello."}],
                options | {"num_predict": 8, "num_gpu": 0, "num_batch": 32},
            )
        )
        assert events[-1]["done"] and events[-1]["eval_count"] > 0

        if models_dir := os.environ.get("OLLAMA_TEST_MODELS_DIR"):
            settings.OLLAMA_MODELS_DIR = Path(models_dir)
            settings.MODEL_IMPORT_DIR = tmp_path
            entries = packaging.package_entries(custom, include_weights=True)
            package = tmp_path / "package.tar"
            package.write_bytes(b"".join(async_to_sync(_collect)(packaging.stream_package(entries))))
            assert package.stat().st_size == packaging.package_size(entries)
            again = _import(package, names[3], user)
            restored = registry.current_version(again)
            assert restored.system_prompt == version.system_prompt
            assert restored.parameters == version.parameters
            assert again.details["weights"] == base.details["weights"]
    finally:
        installed = {item["name"] for item in registry.client().list_models()}
        for name in installed.intersection(names):
            registry.client().delete(name)
    assert not installed.isdisjoint(names)
