"""Model operations. Views and background tasks both go through these functions."""

import re
import shutil
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.db.models import Max, Q
from django.utils import timezone

from ai import compatibility
from ai.ollama import OllamaClient, OllamaError
from ai.ollama.client import normalize_name
from ai.ollama.modelfile import parse_modelfile, parse_parameters
from ai.parameters import InferenceParameters, known_parameters

from .models import LLMModel, ModelVersion

NAME_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}(:[A-Za-z0-9][A-Za-z0-9._-]{0,79})?$"
_name_re = re.compile(NAME_PATTERN)


class ModelOperationError(Exception):
    """The request can't be carried out. The message is shown to the user."""


def client(timeout: float = 30.0) -> OllamaClient:
    return OllamaClient(settings.OLLAMA_BASE_URL, timeout=timeout)


def live_models():
    return LLMModel.objects.filter(deleted_at=None)


def check_name(name: str) -> str:
    if not _name_re.fullmatch(name):
        raise ModelOperationError(
            "Use letters, digits, dots, dashes and underscores, with an optional tag such as 'name:v2'."
        )
    return normalize_name(name)


def ensure_name_free(name: str, kind=LLMModel.Kind.RUNTIME):
    if live_models().filter(kind=kind, name__iexact=name).exists():
        raise ModelOperationError(f"A model named '{name}' already exists.")
    if kind == LLMModel.Kind.RUNTIME:
        # The registry can lag behind Ollama. Creating over an existing name would replace it.
        installed = {normalize_name(item["name"]).lower() for item in client().list_models()}
        if name.lower() in installed:
            raise ModelOperationError(f"Ollama already has a model named '{name}'.")


# ---------------------------------------------------------------- versions


def current_version(model: LLMModel) -> ModelVersion | None:
    return model.versions.order_by("-number").first()


@transaction.atomic
def add_version(model, *, system_prompt="", parameters=None, note="", user=None) -> ModelVersion:
    LLMModel.objects.select_for_update().get(pk=model.pk)  # one version number at a time
    parameters = InferenceParameters(**(parameters or {})).as_options()
    context = parameters.get("num_ctx")
    if context and model.context_length and context > model.context_length:
        raise ModelOperationError(
            f"The context length can't exceed what the model supports ({model.context_length})."
        )
    last = model.versions.aggregate(last=Max("number"))["last"] or 0
    return ModelVersion.objects.create(
        model=model,
        number=last + 1,
        digest=model.digest,
        system_prompt=system_prompt,
        parameters=parameters,
        note=note,
        created_by=user,
    )


# ---------------------------------------------------------------- Ollama sync


def _apply_ollama_facts(model: LLMModel, tag: dict, shown: dict):
    details = shown.get("details") or tag.get("details") or {}
    info = shown.get("model_info") or {}
    architecture = info.get("general.architecture") or details.get("family") or ""
    parsed = parse_modelfile(shown.get("modelfile") or "")
    model.architecture = architecture[:80]
    model.parameter_size = (details.get("parameter_size") or "")[:20]
    model.quantization = (details.get("quantization_level") or "")[:20]
    model.context_length = info.get(f"{architecture}.context_length")
    model.size_bytes = tag.get("size") or 0
    model.digest = tag.get("digest") or ""
    model.details = {
        "format": details.get("format") or "",
        "families": details.get("families") or [],
        "capabilities": shown.get("capabilities") or [],
        "template": shown.get("template") or "",
        "license": (shown.get("license") or "")[:100_000],
        "parameter_count": info.get("general.parameter_count"),
        "embedding_length": info.get(f"{architecture}.embedding_length"),
        "weights": parsed["weights"],
        "adapters": parsed["adapters"],
        "renderer": parsed["renderer"],
        "parser": parsed["parser"],
    }
    model.is_present = True


def register_runtime(name, *, origin, parent=None, description="", user=None, note="") -> LLMModel:
    """Records a model that was just created in Ollama."""
    tag = next((item for item in client().list_models() if normalize_name(item["name"]) == name), None)
    if tag is None:
        raise ModelOperationError(f"Ollama did not list '{name}' after creating it.")
    return _upsert(name, tag, origin=origin, parent=parent, description=description, user=user, note=note)


@transaction.atomic
def _upsert(name, tag, *, origin=LLMModel.Origin.DISCOVERED, note="Found in Ollama", user=None, **fields):
    model = live_models().select_for_update().filter(kind=LLMModel.Kind.RUNTIME, name=name).first()
    is_new = model is None
    if is_new:
        model = LLMModel(name=name, kind=LLMModel.Kind.RUNTIME, origin=origin, created_by=user)
    elif origin != LLMModel.Origin.DISCOVERED:
        # A background sync can register the model a moment before its creator does.
        model.origin, model.created_by = origin, user
    if origin != LLMModel.Origin.DISCOVERED:
        for key, value in fields.items():
            setattr(model, key, value)
    changed = is_new or model.digest != tag.get("digest")
    if changed:
        shown = client().show(name)
        _apply_ollama_facts(model, tag, shown)
    model.is_present = True
    model.save()
    if changed:
        add_version(
            model,
            system_prompt=(shown.get("system") or "")[:50_000],
            parameters=_safe_parameters(shown, model.context_length),
            note=note if is_new else "Changed in Ollama",
            user=user,
        )
    return model


def _safe_parameters(shown: dict, context_length: int | None) -> dict:
    parameters = known_parameters(parse_parameters(shown.get("parameters") or ""))
    if context_length and parameters.get("num_ctx", 0) > context_length:
        parameters["num_ctx"] = context_length
    return parameters


def sync_from_ollama() -> dict:
    """Makes the registry match what Ollama has installed."""
    tags = {normalize_name(tag["name"]): tag for tag in client().list_models()}
    known = dict(live_models().filter(kind=LLMModel.Kind.RUNTIME).values_list("name", "digest"))
    absent = set(
        live_models().filter(kind=LLMModel.Kind.RUNTIME, is_present=False).values_list("name", flat=True)
    )
    failed = []
    for name, tag in tags.items():
        if known.get(name) != tag.get("digest") or name in absent:
            try:
                _upsert(name, tag)
            except OllamaError as exc:  # for example, removed between the two calls
                failed.append({"name": name, "error": str(exc)})
    gone = live_models().filter(kind=LLMModel.Kind.RUNTIME, is_present=True).exclude(name__in=tags)
    removed = gone.update(is_present=False, is_active=False, is_default=False)
    return {
        "installed": len(tags),
        "added": len(set(tags) - set(known)),
        "missing": removed,
        "failed": failed,
    }


# ---------------------------------------------------------------- operations


def _require_runtime(model: LLMModel):
    if model.kind != LLMModel.Kind.RUNTIME:
        raise ModelOperationError("Only models installed in Ollama support this.")
    if not model.is_present:
        raise ModelOperationError("Ollama no longer has this model.")


def clone(model, name, *, user, description="") -> LLMModel:
    _require_runtime(model)
    name = check_name(name)
    ensure_name_free(name)
    source = current_version(model)
    client().copy(model.name, name)
    copy = register_runtime(
        name,
        origin=LLMModel.Origin.CLONED,
        parent=model,
        description=description,
        user=user,
        note=f"Cloned from {model.name}",
    )
    mine = current_version(copy)
    if source and (source.parameters, source.system_prompt) != (mine.parameters, mine.system_prompt):
        # Settings saved in the platform are not in Ollama, so carry them over too.
        add_version(
            copy,
            system_prompt=source.system_prompt,
            parameters=source.parameters,
            note=f"Settings copied from {model.name} v{source.number}",
            user=user,
        )
    return copy


def customize(model, name, *, system_prompt, parameters, user, description="") -> LLMModel:
    """Bakes a system prompt and parameters into a new Ollama model."""
    _require_runtime(model)
    name = check_name(name)
    ensure_name_free(name)
    parameters = InferenceParameters(**parameters).as_options()
    if parameters.get("num_ctx", 0) > (model.context_length or float("inf")):
        raise ModelOperationError(
            f"The context length can't exceed what the model supports ({model.context_length})."
        )
    client().create(name, from_=model.name, system=system_prompt, parameters=parameters)
    return register_runtime(
        name,
        origin=LLMModel.Origin.CUSTOMIZED,
        parent=model,
        description=description,
        user=user,
        note=f"Customized from {model.name}",
    )


@transaction.atomic
def set_active(model, active: bool):
    model = live_models().select_for_update().get(pk=model.pk)
    _require_runtime(model)
    if active and compatibility_report(model)["inference"]["status"] != compatibility.READY:
        raise ModelOperationError("This model does not generate text, so users can't run prompts on it.")
    if not active and model.is_default:
        raise ModelOperationError("Choose another default model first.")
    model.is_active = active
    model.save(update_fields=["is_active", "updated_at"])
    return model


@transaction.atomic
def set_default(model):
    # Lock the current default and the new one in a fixed order.
    rows = list(live_models().select_for_update().filter(Q(is_default=True) | Q(pk=model.pk)).order_by("pk"))
    model = next((row for row in rows if row.pk == model.pk), None)
    if model is None:
        raise ModelOperationError("This model was deleted.")
    _require_runtime(model)
    if not model.is_active:
        raise ModelOperationError("Activate the model before making it the default.")
    LLMModel.objects.filter(is_default=True).update(is_default=False)
    model.is_default = True
    model.save(update_fields=["is_default", "updated_at"])
    return model


def set_training_base(model, selected: bool):
    if model.kind != LLMModel.Kind.CHECKPOINT:
        raise ModelOperationError("Only training checkpoints can be a base for fine-tuning.")
    report = compatibility_report(model)["training"]
    if selected and report["status"] != compatibility.READY:
        raise ModelOperationError(report["summary"])
    model.is_training_base = selected
    model.save(update_fields=["is_training_base", "updated_at"])
    return model


@transaction.atomic
def delete(model):
    model = live_models().select_for_update().get(pk=model.pk)
    if model.is_default:
        raise ModelOperationError("Choose another default model before deleting this one.")
    model.deleted_at = timezone.now()
    model.is_active = model.is_training_base = model.is_present = False
    model.save()
    # External deletes come last: if one fails, the exception rolls the row back.
    if model.kind == LLMModel.Kind.RUNTIME:
        try:
            client().delete(model.name)
        except OllamaError as exc:
            if exc.status != 404:
                raise
    elif model.owns_files:
        folder = Path(model.storage_path)
        if folder.parent != settings.CHECKPOINT_DIR:
            raise ModelOperationError("The model's files are outside the checkpoint folder.")
        shutil.rmtree(folder, ignore_errors=False)


def compatibility_report(model: LLMModel) -> dict:
    if model.kind == LLMModel.Kind.RUNTIME:
        return compatibility.check_runtime_model(
            model.architecture, model.quantization, model.details.get("capabilities", [])
        ).as_dict()
    check = (
        compatibility.check_checkpoint
        if model.kind == LLMModel.Kind.CHECKPOINT
        else compatibility.check_adapter
    )
    return check(model.details["checkpoint"]).as_dict()
