import hashlib
import json
import struct
import uuid
import zlib

import httpx
import pytest
from rest_framework.test import APIClient

from ai.ollama import OllamaClient
from ai.retrieval.client import ModelInfo, ServiceError
from ai.retrieval.keywords import terms
from ai.retrieval.qdrant import QdrantClient
from apps.accounts.management.commands.bootstrap import seed_roles
from apps.accounts.models import Role, User

PASSWORD = "Correct-Horse-9-Battery"


def _no_service():
    raise ServiceError("This test does not use the search services.")


@pytest.fixture(autouse=True)
def environment(settings, tmp_path, monkeypatch):
    settings.DATA_DIR = tmp_path / "data"
    settings.UPLOAD_DIR = settings.DATA_DIR / "uploads"
    settings.CHECKPOINT_DIR = settings.DATA_DIR / "checkpoints"
    settings.DOCUMENT_DIR = settings.DATA_DIR / "documents"
    settings.MODEL_IMPORT_DIR = tmp_path / "imports"
    settings.OLLAMA_MODELS_DIR = tmp_path / "ollama"
    settings.MIN_FREE_DISK_BYTES = 0
    settings.CELERY_TASK_ALWAYS_EAGER = True
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
    for folder in (settings.DATA_DIR, settings.MODEL_IMPORT_DIR, settings.OLLAMA_MODELS_DIR / "blobs"):
        folder.mkdir(parents=True)
    monkeypatch.setattr("apps.retrieval.services.encoder", _no_service)
    monkeypatch.setattr("apps.retrieval.services.vectors", _no_service)
    from django.core.cache import cache

    from config.celery import app

    app.conf.task_always_eager = True
    cache.clear()


@pytest.fixture
def make_user(db):
    seed_roles()

    def make(role="user", username=None, **extra):
        extra.setdefault("must_change_password", False)
        return User.objects.create_user(
            username or role, password=PASSWORD, role=Role.objects.get(slug=role), **extra
        )

    return make


@pytest.fixture
def api(make_user):
    """api("ai_admin") returns a client signed in with that role."""

    def sign_in(role):
        user = User.objects.filter(username=role).first() or make_user(role)
        client = APIClient()
        client.force_login(user)
        return client

    return sign_in


def gguf_bytes(architecture="llama", file_type=15, kind="model", context=8192, extra=b"", keys=0):
    def text(value):
        raw = value.encode()
        return struct.pack("<Q", len(raw)) + raw

    entries = [
        text("general.architecture") + struct.pack("<I", 8) + text(architecture),
        text("general.type") + struct.pack("<I", 8) + text(kind),
        text("tokenizer.ggml.tokens") + struct.pack("<IIQ", 9, 8, 2) + text("a") + text("bc"),
        text("tokenizer.ggml.scores") + struct.pack("<IIQ", 9, 6, 2) + struct.pack("<ff", 1, 2),
        text(f"{architecture}.context_length") + struct.pack("<II", 4, context),
        text("general.file_type") + struct.pack("<II", 4, file_type),
    ]
    header = b"GGUF" + struct.pack("<IQQ", 3, 1, keys or len(entries))
    return header + b"".join(entries) + extra


def safetensors_bytes(shape=(4, 8), dtype="F16", width=2):
    size = shape[0] * shape[1] * width
    header = json.dumps({"w": {"dtype": dtype, "shape": shape, "data_offsets": [0, size]}}).encode()
    return struct.pack("<Q", len(header)) + header + b"\1" * size


def checkpoint_files(**config):
    base = {"architectures": ["LlamaForCausalLM"], "model_type": "llama", "max_position_embeddings": 4096}
    return {
        "config.json": json.dumps(base | config).encode(),
        "tokenizer.json": b"{}",
        "tokenizer_config.json": b'{"chat_template": "x"}',
        "model.safetensors": safetensors_bytes(),
    }


class FakeOllama:
    """Enough of Ollama's API to test the registry without a server."""

    def __init__(self, blob_dir):
        self.blob_dir, self.models, self.requests, self.down = blob_dir, {}, [], False

    def add(
        self, name, weights=b"weights", system="", parameters="", family="llama", quant="Q4_K_M", **extra
    ):
        digest = hashlib.sha256(weights).hexdigest()
        (self.blob_dir / f"sha256-{digest}").write_bytes(weights)
        self.models[name] = {
            "weights": digest,
            "system": system,
            "parameters": parameters,
            "template": "{{ .Prompt }}",
            "digest": hashlib.sha256(f"{digest}{system}{parameters}{extra}".encode()).hexdigest(),
            "family": family,
            "quant": quant,
            "capabilities": ["completion"],
            "directives": "",
            **extra,
        }

    def __call__(self, request):
        if self.down:
            raise httpx.ConnectError("refused")
        path = request.url.path
        if path.startswith("/api/blobs/"):
            blob = self.blob_dir / path.rsplit("/", 1)[1].replace(":", "-")
            if request.method == "HEAD":
                return httpx.Response(200 if blob.exists() else 404)
            data = request.read()
            if hashlib.sha256(data).hexdigest() != blob.name[7:]:
                return httpx.Response(400, json={"error": "digest mismatch"})
            blob.write_bytes(data)
            return httpx.Response(201)
        body = json.loads(request.read() or b"{}")
        self.requests.append((path, body))
        if path == "/api/version":
            return httpx.Response(200, json={"version": "0.40.26"})
        if path == "/api/tags":
            return httpx.Response(
                200,
                json={
                    "models": [{"name": n, "size": 7, "digest": m["digest"]} for n, m in self.models.items()]
                },
            )
        if path == "/api/create":
            return self.create(body)
        source = body.get("source") or body.get("model")
        if source not in self.models:
            return httpx.Response(404, json={"error": f"model '{source}' not found"})
        model = self.models[source]
        if path == "/api/copy":
            self.models[body["destination"]] = dict(model)
        elif path == "/api/delete":
            del self.models[source]
        elif path == "/api/show":
            return httpx.Response(200, json=self.show(model))
        return httpx.Response(200, json={})

    def create(self, body):
        if "from" in body:
            weights = (self.blob_dir / f"sha256-{self.models[body['from']]['weights']}").read_bytes()
        else:
            digest = next(iter(body["files"].values()))
            weights = (self.blob_dir / digest.replace(":", "-")).read_bytes()
        lines = []
        for key, value in (body.get("parameters") or {}).items():
            for item in value if isinstance(value, list) else [value]:
                lines.append(f"{key:30} {json.dumps(item)}")
        self.add(body["model"], weights, body.get("system", ""), "\n".join(lines))
        return httpx.Response(200, text='{"status":"writing manifest"}\n{"status":"success"}\n')

    def show(self, model):
        family = model["family"]
        return {
            "modelfile": f"# comment\nFROM /root/.ollama/models/blobs/sha256-{model['weights']}\n"
            + model["directives"],
            "parameters": model["parameters"],
            "system": model["system"],
            "template": model["template"],
            "details": {"family": family, "quantization_level": model["quant"], "parameter_size": "1B"},
            "model_info": {"general.architecture": family, f"{family}.context_length": 8192},
            "capabilities": model["capabilities"],
        }


@pytest.fixture
def ollama(monkeypatch, settings, environment):
    fake = FakeOllama(settings.OLLAMA_MODELS_DIR / "blobs")
    monkeypatch.setattr(
        "apps.model_registry.registry.client",
        lambda timeout=30: OllamaClient("http://ollama", transport=httpx.MockTransport(fake)),
    )
    return fake


class FakeEncoder:
    """Vectors and scores made from the words themselves, so that results can be predicted."""

    DIMENSIONS = 512

    def __init__(self, name):
        self.name, self.down, self.calls = name, set(), []

    def _check(self, part):
        self.calls.append(part)
        if part in self.down:
            raise ServiceError("down")

    def info(self):
        self._check("info")
        return ModelInfo(self.name, self.DIMENSIONS, "words", min_similarity=2, min_relevance=0.3)

    def embed(self, texts, kind):
        self._check("embed")
        vectors = []
        for text in texts:
            vector = [0.0] * self.DIMENSIONS
            for term in terms(text):
                vector[zlib.crc32(term.encode()) % self.DIMENSIONS] += 1.0
            vectors.append(vector if any(vector) else [1.0] * self.DIMENSIONS)
        return vectors

    def rerank(self, pairs):
        """The share of the question's words that the passage contains."""
        self._check("rerank")
        return [len(set(terms(q)) & set(terms(t))) / max(1, len(set(terms(q)))) for q, t in pairs]


@pytest.fixture
def search_services(monkeypatch, settings, environment):
    """A predictable encoder and a real Qdrant, with a collection of its own."""
    encoder = FakeEncoder(f"test-{uuid.uuid4().hex[:8]}")
    vectors = QdrantClient(settings.QDRANT_URL)
    monkeypatch.setattr("apps.retrieval.services.encoder", lambda: encoder)
    monkeypatch.setattr("apps.retrieval.services.vectors", lambda: vectors)
    yield encoder
    vectors.drop_collection(encoder.info().collection)
