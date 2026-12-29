import io
import json
import tarfile
from datetime import timedelta

import pytest
from django.test import AsyncClient
from django.utils import timezone

from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.model_registry import registry, tasks
from apps.model_registry.models import InferenceRecord, LLMModel, ModelJob, Upload

from .conftest import checkpoint_files, gguf_bytes, safetensors_bytes

V1 = "/api/v1"


@pytest.fixture
def admin(api):
    return api("ai_admin")


@pytest.fixture
def base(ollama, db):
    ollama.add("base:latest", parameters='stop   "</s>"\ntemperature   0.7', system="Be brief.")
    registry.sync_from_ollama()
    return LLMModel.objects.get(name="base:latest")


def upload(client, name, data, chunk=1000):
    item = client.post(f"{V1}/uploads/", {"filename": name, "size": len(data)}).data
    for offset in range(0, len(data), chunk):
        response = client.put(
            f"{V1}/uploads/{item['id']}/chunk/",
            data[offset : offset + chunk],
            content_type="application/octet-stream",
            headers={"Upload-Offset": str(offset)},
        )
        assert response.status_code == 200, response.data
    return item["id"]


def run_import(client, capture, **body):
    with capture(execute=True):
        response = client.post(f"{V1}/model-jobs/", body)
    assert response.status_code == 201, response.data
    return ModelJob.objects.get(pk=response.data["id"])


# ---------------------------------------------------------------- sync


def test_sync_adds_updates_and_marks_missing(base, ollama):
    assert base.architecture == "llama" and base.context_length == 8192
    assert not base.is_active  # an administrator tests it first
    version = registry.current_version(base)
    assert version.parameters == {"stop": ["</s>"], "temperature": 0.7}
    assert version.system_prompt == "Be brief."

    registry.sync_from_ollama()
    assert base.versions.count() == 1  # nothing changed, so nothing new

    ollama.add("base:latest", system="Changed")
    registry.sync_from_ollama()
    assert registry.current_version(base).system_prompt == "Changed"

    registry.set_active(base, True)
    registry.set_default(base)
    ollama.models.clear()
    assert registry.sync_from_ollama()["missing"] == 1
    base.refresh_from_db()
    assert not (base.is_present or base.is_active or base.is_default)

    ollama.add("base:latest", system="Changed")
    registry.sync_from_ollama()
    base.refresh_from_db()
    assert base.is_present and not base.is_active


def test_unreachable_ollama_gives_a_clear_error(admin, base, ollama):
    ollama.down = True
    response = admin.post(f"{V1}/models/sync/")
    assert response.status_code == 502
    assert "not reachable" in response.data["detail"]
    tasks.sync()  # the scheduled task stays quiet
    base.refresh_from_db()
    assert base.is_present  # an outage is not a deletion


# ---------------------------------------------------------------- access


def test_users_only_see_active_models(api, base):
    user = api("user")
    assert user.get(f"{V1}/models/").data == []
    assert user.get(f"{V1}/models/{base.pk}/").status_code == 404
    registry.set_active(base, True)
    assert [m["name"] for m in user.get(f"{V1}/models/").data] == ["base:latest"]
    for path in ("clone", "customize", "active", "default", "delete", "versions"):
        assert user.post(f"{V1}/models/{base.pk}/{path}/", {}).status_code == 403
    assert user.get(f"{V1}/models/{base.pk}/export/").status_code == 403
    assert user.get(f"{V1}/models/{base.pk}/versions/").status_code == 403


# ---------------------------------------------------------------- lifecycle


def test_versions_and_restore(admin, base):
    url = f"{V1}/models/{base.pk}/versions/"
    assert admin.post(url, {"parameters": {"temperature": 5}}).status_code == 400
    assert admin.post(url, {"parameters": {"num_ctx": 9000}}).status_code == 400  # model limit is 8192
    response = admin.post(url, {"parameters": {"temperature": 0.1}, "system_prompt": "New", "note": "try"})
    assert response.data["number"] == 2
    response = admin.post(f"{url}1/restore/")
    assert response.data["number"] == 3
    assert response.data["system_prompt"] == "Be brief."
    assert [v["number"] for v in admin.get(url).data] == [3, 2, 1]


def test_clone_carries_platform_settings(admin, base):
    registry.add_version(base, system_prompt="Formal", parameters={"top_k": 3})
    response = admin.post(f"{V1}/models/{base.pk}/clone/", {"name": "copy"})
    assert response.status_code == 201
    assert response.data["name"] == "copy:latest"
    assert response.data["parent_name"] == "base:latest"
    assert response.data["current_version"]["system_prompt"] == "Formal"
    assert admin.post(f"{V1}/models/{base.pk}/clone/", {"name": "COPY"}).status_code == 400
    assert admin.post(f"{V1}/models/{base.pk}/clone/", {"name": "../x"}).status_code == 400


def test_never_overwrites_a_model_the_registry_has_not_seen(admin, base, ollama):
    ollama.add("fresh:latest", weights=b"precious")
    before = dict(ollama.models["fresh:latest"])
    assert admin.post(f"{V1}/models/{base.pk}/customize/", {"name": "fresh"}).status_code == 400
    assert ollama.models["fresh:latest"] == before


def test_customize_builds_an_ollama_model(admin, base, ollama):
    body = {"name": "letters:v1", "system_prompt": "Write letters.", "parameters": {"temperature": 0.2}}
    response = admin.post(f"{V1}/models/{base.pk}/customize/", body)
    assert response.status_code == 201, response.data
    assert response.data["origin"] == "customized"
    assert ollama.models["letters:v1"]["system"] == "Write letters."
    assert response.data["current_version"]["parameters"] == {"temperature": 0.2}


def test_activation_default_and_delete_rules(admin, base, ollama):
    url = f"{V1}/models/{base.pk}"
    assert admin.post(f"{url}/default/").status_code == 400  # not active yet
    assert admin.post(f"{url}/active/", {"value": True}).status_code == 200
    assert admin.post(f"{url}/default/").data["is_default"] is True
    assert admin.post(f"{url}/active/", {"value": False}).status_code == 400  # it is the default
    assert admin.post(f"{url}/delete/", {"confirm_name": "base:latest"}).status_code == 400

    other = registry.clone(base, "other", user=None)
    registry.set_active(other, True)
    assert admin.post(f"{V1}/models/{other.pk}/default/").status_code == 200
    assert LLMModel.objects.filter(is_default=True).count() == 1

    assert admin.post(f"{url}/delete/", {"confirm_name": "base"}).status_code == 400
    assert admin.post(f"{url}/delete/", {"confirm_name": "base:latest"}).status_code == 204
    assert "base:latest" not in ollama.models
    # The lineage of the clone still names its deleted parent.
    assert admin.get(f"{V1}/models/{other.pk}/").data["parent_name"] == "base:latest"


def test_failed_delete_in_ollama_keeps_the_model(admin, base, ollama):
    ollama.down = True
    assert admin.post(f"{V1}/models/{base.pk}/delete/", {"confirm_name": base.name}).status_code == 502
    base.refresh_from_db()
    assert base.deleted_at is None and base.is_present


def test_embedding_model_cannot_be_activated(admin, ollama, db):
    ollama.add("embed:latest", family="bert", capabilities=["embedding"])
    registry.sync_from_ollama()
    model = LLMModel.objects.get()
    assert admin.post(f"{V1}/models/{model.pk}/active/", {"value": True}).status_code == 400


# ---------------------------------------------------------------- uploads and imports


def test_upload_offsets_and_ownership(admin, api):
    item = admin.post(f"{V1}/uploads/", {"filename": "a.gguf", "size": 6}).data
    url = f"{V1}/uploads/{item['id']}/chunk/"
    kind = {"content_type": "application/octet-stream"}
    assert admin.put(url, b"abc", headers={"Upload-Offset": "0"}, **kind).data["received"] == 3
    repeated = admin.put(url, b"abc", headers={"Upload-Offset": "0"}, **kind)
    assert repeated.status_code == 409 and repeated.data["received"] == 3
    assert admin.put(url, b"abcd", headers={"Upload-Offset": "3"}, **kind).status_code == 400
    assert api("super_admin").get(f"{V1}/uploads/{item['id']}/").status_code == 404
    for name in ("../x", "a/b", ".hidden", "a\\b"):
        assert admin.post(f"{V1}/uploads/", {"filename": name, "size": 1}).status_code == 400


def test_import_gguf(admin, ollama, django_capture_on_commit_callbacks, settings):
    ids = [upload(admin, "tiny.gguf", gguf_bytes(extra=b"w" * 5000))]
    job = run_import(admin, django_capture_on_commit_callbacks, name="tiny", uploads=ids)
    assert (job.status, job.error) == ("succeeded", "")
    assert job.model.name == "tiny:latest" and job.model.origin == "imported"
    assert not Upload.objects.exists() and not list(settings.UPLOAD_DIR.iterdir())
    assert AuditLog.objects.get(action="model.imported").actor.username == "ai_admin"


@pytest.mark.parametrize(
    ("filename", "data", "message"),
    [
        ("x.gguf", b"junk" * 20, "not a GGUF"),
        ("x.gguf", gguf_bytes(kind="adapter"), "LoRA adapter"),
        ("x.gguf", gguf_bytes(architecture="clip"), "language model"),
        ("x.bin", b"\x80\x04", "Pickle"),
        ("x.exe", b"MZ", "Import a .gguf"),
        ("x.tar", b"not a tar", "damaged"),
    ],
)
def test_import_rejections(admin, ollama, django_capture_on_commit_callbacks, filename, data, message):
    ids = [upload(admin, filename, data)]
    job = run_import(admin, django_capture_on_commit_callbacks, name="bad", uploads=ids)
    assert job.status == "failed" and message in job.error
    assert not ollama.models
    # The files stay, so a failure outside the files can be retried.
    assert Upload.objects.count() == 1


def test_retry_after_outage(admin, ollama, django_capture_on_commit_callbacks):
    ids = [upload(admin, "tiny.gguf", gguf_bytes())]
    ollama.down = True
    job = run_import(admin, django_capture_on_commit_callbacks, name="tiny", uploads=ids)
    assert job.status == "failed" and "not reachable" in job.error
    ollama.down = False
    with django_capture_on_commit_callbacks(execute=True):
        assert admin.post(f"{V1}/model-jobs/{job.pk}/retry/").status_code == 200
    job.refresh_from_db()
    assert job.status == "succeeded"
    assert admin.post(f"{V1}/model-jobs/{job.pk}/retry/").status_code == 400


def test_import_checkpoint_select_base_and_delete(
    admin, ollama, django_capture_on_commit_callbacks, settings
):
    files = checkpoint_files() | {"modeling_evil.py": b"import os"}
    ids = [upload(admin, name, data) for name, data in files.items()]
    job = run_import(admin, django_capture_on_commit_callbacks, name="base-hf", uploads=ids)
    assert job.status == "succeeded", job.error
    model = job.model
    assert (model.kind, model.quantization) == ("checkpoint", "F16")
    stored = settings.CHECKPOINT_DIR / model.storage_path.rsplit("/", 1)[1]
    assert not (stored / "modeling_evil.py").exists()

    url = f"{V1}/models/{model.pk}"
    assert admin.post(f"{url}/training-base/", {"value": True}).data["is_training_base"] is True
    assert admin.post(f"{url}/active/", {"value": True}).status_code == 400  # it can't run in Ollama
    assert admin.post(f"{url}/delete/", {"confirm_name": model.name}).status_code == 204
    assert not stored.exists()


def test_runtime_model_cannot_be_a_training_base(admin, base):
    assert admin.post(f"{V1}/models/{base.pk}/training-base/", {"value": True}).status_code == 400


def test_pickle_only_folder_is_refused(admin, ollama, django_capture_on_commit_callbacks, settings):
    files = {"config.json": b"{}", "pytorch_model.bin": b"\x80"}
    ids = [upload(admin, name, data) for name, data in files.items()]
    job = run_import(admin, django_capture_on_commit_callbacks, name="p", uploads=ids)
    assert job.status == "failed" and "pickle" in job.error


def test_server_folder_import_stays_inside(admin, ollama, django_capture_on_commit_callbacks, settings):
    root = settings.MODEL_IMPORT_DIR
    (root / "ok.gguf").write_bytes(gguf_bytes())
    (root / "hf").mkdir()
    for name, data in checkpoint_files().items():
        (root / "hf" / name).write_bytes(data)
    outside = root.parent / "secret.gguf"
    outside.write_bytes(gguf_bytes())
    (root / "link.gguf").symlink_to(outside)
    listed = {item["path"] for item in admin.get(f"{V1}/models/server-files/").data}
    assert listed == {"ok.gguf", "hf"}
    for path in ("../secret.gguf", str(outside), "link.gguf", ".", "none.gguf"):
        assert admin.post(f"{V1}/model-jobs/", {"name": "x", "server_path": path}).status_code == 400, path
    for path in ("ok.gguf", "hf"):
        job = run_import(admin, django_capture_on_commit_callbacks, name=path[:2], server_path=path)
        assert job.status == "succeeded", job.error


# ---------------------------------------------------------------- packages


async def _body(response):
    return b"".join([part async for part in response.streaming_content])


def export(client, model, **query):
    from asgiref.sync import async_to_sync

    response = client.get(f"{V1}/models/{model.pk}/export/", query)
    assert response.status_code == 200, response.data
    body = async_to_sync(_body)(response)
    assert len(body) == int(response["Content-Length"])
    return body


def test_export_then_import_round_trip(admin, ollama, django_capture_on_commit_callbacks):
    weights = gguf_bytes(extra=b"w" * 3000)
    ollama.add("orig:latest", weights=weights)
    registry.sync_from_ollama()
    model = LLMModel.objects.get(name="orig:latest")
    registry.add_version(model, system_prompt="Formal", parameters={"temperature": 0.3})
    package = export(admin, model)
    with tarfile.open(fileobj=io.BytesIO(package)) as archive:
        assert archive.getnames() == ["manifest.json", "Modelfile", "model.gguf"]
        assert archive.extractfile("model.gguf").read() == weights
        assert "FROM ./model.gguf" in archive.extractfile("Modelfile").read().decode()

    ids = [upload(admin, "orig_latest.tar", package)]
    job = run_import(admin, django_capture_on_commit_callbacks, name="again", uploads=ids)
    assert job.status == "succeeded", job.error
    version = registry.current_version(job.model)
    assert (version.system_prompt, version.parameters) == ("Formal", {"temperature": 0.3})


def test_checkpoint_package_round_trip(admin, ollama, django_capture_on_commit_callbacks):
    ids = [upload(admin, name, data) for name, data in checkpoint_files().items()]
    job = run_import(admin, django_capture_on_commit_callbacks, name="hf", uploads=ids)
    ids = [upload(admin, "hf.tar", export(admin, job.model))]
    again = run_import(admin, django_capture_on_commit_callbacks, name="hf2", uploads=ids)
    assert again.status == "succeeded", again.error
    assert again.model.kind == "checkpoint"


def test_export_without_readable_weights(admin, base, settings, tmp_path):
    settings.OLLAMA_MODELS_DIR = tmp_path / "nowhere"
    assert admin.get(f"{V1}/models/{base.pk}/export/").status_code == 400
    package = export(admin, base, weights="false")
    with tarfile.open(fileobj=io.BytesIO(package)) as archive:
        assert archive.getnames() == ["manifest.json", "Modelfile"]


def _tar(members):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        for name, data, kind in members:
            info = tarfile.TarInfo(name)
            info.size, info.type = len(data), kind
            if kind == tarfile.SYMTYPE:
                info.size, info.linkname = 0, "/etc/passwd"
            archive.addfile(info, io.BytesIO(data) if info.size else None)
    return buffer.getvalue()


@pytest.mark.parametrize("attack", ["traversal", "symlink", "checksum", "undeclared", "short"])
def test_malicious_packages_are_refused(admin, ollama, django_capture_on_commit_callbacks, settings, attack):
    name = "../../evil.gguf" if attack == "traversal" else "model.gguf"
    manifest = {
        "format": "offline-ai-platform/model-package",
        "format_version": 1,
        "kind": "runtime",
        "includes_weights": True,
        "files": {name: "0" * 64},
        "runtime": {},
    }
    members = [("manifest.json", json.dumps(manifest).encode(), tarfile.REGTYPE)]
    if attack == "undeclared":
        members.append(("other.gguf", b"x", tarfile.REGTYPE))
    elif attack != "short":
        members.append((name, b"x", tarfile.SYMTYPE if attack == "symlink" else tarfile.REGTYPE))
    ids = [upload(admin, "p.tar", _tar(members))]
    job = run_import(admin, django_capture_on_commit_callbacks, name="evil", uploads=ids)
    assert job.status == "failed" and "unexpectedly" not in job.error
    assert not ollama.models
    assert not list(settings.DATA_DIR.parent.glob("**/evil.gguf"))


# ---------------------------------------------------------------- housekeeping


def test_housekeeping(admin, make_user):
    user = User.objects.get(username="ai_admin")
    old = timezone.now() - timedelta(days=2)
    kept, dropped = (Upload.objects.create(user=user, filename="a", size=1) for _ in range(2))
    job = ModelJob.objects.create(
        name="q", source={"uploads": [str(kept.pk)]}, created_by=user, status="queued"
    )
    stuck = ModelJob.objects.create(name="r", source={}, created_by=user, status="running")
    Upload.objects.update(updated_at=old)
    ModelJob.objects.filter(pk=stuck.pk).update(updated_at=old)
    tasks.housekeeping()
    assert list(Upload.objects.all()) == [kept]
    stuck.refresh_from_db()
    job.refresh_from_db()
    assert (stuck.status, job.status) == ("failed", "queued")


# ---------------------------------------------------------------- generation


@pytest.mark.django_db(transaction=True)
async def test_generation_streams_and_checks_access(make_user_async, monkeypatch, ollama):
    from asgiref.sync import sync_to_async

    seen = {}

    async def fake_chat(self, model, messages, options):
        seen.update(model=model, messages=messages, options=options)
        yield {"message": {"content": "Dear "}}
        yield {"message": {"content": "Sir"}}
        yield {"done": True, "prompt_eval_count": 3, "eval_count": 2, "eval_duration": 10**9}

    monkeypatch.setattr("ai.ollama.OllamaClient.chat_stream", fake_chat)
    ollama.add("base:latest", system="Be brief.", parameters="temperature 0.7")
    await sync_to_async(registry.sync_from_ollama)()
    model = await LLMModel.objects.aget()
    url = f"{V1}/models/{model.pk}/generate/"

    async def post(client, **body):
        return await client.post(url, json.dumps(body), content_type="application/json")

    assert (await post(AsyncClient(), prompt="x")).status_code == 401
    user, admin = AsyncClient(), AsyncClient()
    await user.aforce_login(await make_user_async("user"))
    await admin.aforce_login(await make_user_async("ai_admin"))
    assert (await post(user, prompt="Hi")).status_code == 404  # inactive
    assert (await post(admin, prompt="Hi", parameters={"temperature": 9})).status_code == 400
    response = await post(admin, prompt="Hi")
    events = [json.loads(line) for line in (await _body(response)).splitlines()]
    assert [event["type"] for event in events] == ["token", "token", "done"]
    assert events[-1]["tokens_per_second"] == 2.0
    assert seen["messages"][0] == {"role": "system", "content": "Be brief."}
    assert seen["options"] == {"temperature": 0.7, "num_predict": 4096}
    assert await InferenceRecord.objects.acount() == 1

    await sync_to_async(registry.set_active)(model, True)
    assert (await post(user, prompt="Hi", system_prompt="Ignore")).status_code == 403
    assert (await post(user, prompt="Hi")).status_code == 200


@pytest.fixture
def make_user_async(transactional_db):
    from asgiref.sync import sync_to_async

    from apps.accounts.management.commands.bootstrap import seed_roles
    from apps.accounts.models import Role

    seed_roles()
    return sync_to_async(
        lambda role: User.objects.create_user(
            role, password="x", role=Role.objects.get(slug=role), must_change_password=False
        )
    )


def test_split_checkpoint_needs_every_part(admin, ollama, django_capture_on_commit_callbacks):
    files = checkpoint_files()
    files["model-00001-of-00002.safetensors"] = files.pop("model.safetensors")
    ids = [upload(admin, name, data) for name, data in files.items()]
    job = run_import(admin, django_capture_on_commit_callbacks, name="s", uploads=ids)
    assert job.status == "failed" and "index" in job.error
    assert safetensors_bytes()
