import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q


class LLMModel(models.Model):
    """One model the platform knows about.

    `kind` separates what can run from what can be trained: a RUNTIME model lives in Ollama and
    serves inference, a CHECKPOINT is a Hugging Face folder used for training, and an ADAPTER is a
    LoRA delta that belongs to a base model.
    """

    class Kind(models.TextChoices):
        RUNTIME = "runtime", "Ollama model"
        CHECKPOINT = "checkpoint", "Training checkpoint"
        ADAPTER = "adapter", "LoRA adapter"

    class Origin(models.TextChoices):
        DISCOVERED = "discovered", "Found in Ollama"
        IMPORTED = "imported", "Imported"
        CLONED = "cloned", "Cloned"
        CUSTOMIZED = "customized", "Customized"
        FINE_TUNED = "fine_tuned", "Fine-tuned"

    # For a runtime model, this is its full Ollama name including the tag.
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True, max_length=2000)
    kind = models.CharField(max_length=16, choices=Kind.choices)
    origin = models.CharField(max_length=16, choices=Origin.choices)
    parent = models.ForeignKey("self", on_delete=models.PROTECT, null=True, related_name="derived")

    architecture = models.CharField(max_length=80, blank=True)
    parameter_size = models.CharField(max_length=20, blank=True)
    quantization = models.CharField(max_length=20, blank=True)
    context_length = models.PositiveIntegerField(null=True)
    size_bytes = models.BigIntegerField(default=0)
    digest = models.CharField(max_length=64, blank=True)
    details = models.JSONField(default=dict)

    # Runtime: may ordinary users run it? New models stay off until an administrator tests them.
    is_active = models.BooleanField(default=False)
    is_default = models.BooleanField(default=False)
    # Checkpoint: chosen as a base for fine-tuning.
    is_training_base = models.BooleanField(default=False)
    # False when Ollama no longer has the model, for example after `ollama rm`.
    is_present = models.BooleanField(default=True)

    storage_path = models.CharField(max_length=500, blank=True)
    # True when the platform copied the files, so deleting the model may delete them too.
    owns_files = models.BooleanField(default=False)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    # Deleted models keep their row, so the lineage of models built from them stays readable.
    deleted_at = models.DateTimeField(null=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["kind", "name"], condition=Q(deleted_at=None), name="unique_live_model_name"
            ),
            models.UniqueConstraint(
                fields=["is_default"], condition=Q(is_default=True), name="one_default_model"
            ),
            models.CheckConstraint(
                condition=Q(is_default=False)
                | Q(is_active=True, is_present=True, deleted_at=None, kind="runtime"),
                name="default_model_is_usable",
            ),
        ]

    def __str__(self):
        return self.name


class ModelVersion(models.Model):
    """An immutable set of inference settings. The highest number is the one in use."""

    model = models.ForeignKey(LLMModel, on_delete=models.CASCADE, related_name="versions")
    number = models.PositiveIntegerField()
    digest = models.CharField(max_length=64, blank=True)
    system_prompt = models.TextField(blank=True, max_length=50_000)
    parameters = models.JSONField(default=dict)
    note = models.CharField(max_length=300, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-number"]
        constraints = [models.UniqueConstraint(fields=["model", "number"], name="unique_version_number")]

    def __str__(self):
        return f"{self.model} v{self.number}"


class ModelJob(models.Model):
    """A background import. Later phases add conversion and packaging jobs."""

    class Status(models.TextChoices):
        QUEUED = "queued"
        RUNNING = "running"
        SUCCEEDED = "succeeded"
        FAILED = "failed"

    name = models.CharField(max_length=200)
    source = models.JSONField()  # {"uploads": [ids]} or {"server_path": "..."}
    description = models.TextField(blank=True, max_length=2000)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.QUEUED)
    step = models.CharField(max_length=200, blank=True)
    progress = models.PositiveSmallIntegerField(default=0)
    error = models.TextField(blank=True)
    model = models.ForeignKey(LLMModel, on_delete=models.SET_NULL, null=True, related_name="jobs")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)
    finished_at = models.DateTimeField(null=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Import {self.name}"


class Upload(models.Model):
    """A file being uploaded in chunks. The bytes are in UPLOAD_DIR, named by id."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    filename = models.CharField(max_length=255)
    size = models.BigIntegerField()
    received = models.BigIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.filename

    @property
    def path(self):
        return settings.UPLOAD_DIR / f"{self.id}.part"

    @property
    def is_complete(self):
        return self.received == self.size


class InferenceRecord(models.Model):
    """Timing of one generation. Prompts and answers are not stored."""

    model = models.ForeignKey(LLMModel, on_delete=models.CASCADE, related_name="inferences")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    succeeded = models.BooleanField()
    prompt_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    first_token_ms = models.PositiveIntegerField(null=True)
    total_ms = models.PositiveIntegerField(default=0)
    tokens_per_second = models.FloatField(null=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.model} at {self.created_at}"
