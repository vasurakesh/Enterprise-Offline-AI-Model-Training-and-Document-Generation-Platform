from django.conf import settings
from django.db import models

from apps.model_registry.models import LLMModel


class Conversation(models.Model):
    """Questions and answers of one person. Nobody else can open them, administrators included."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="conversations")
    title = models.CharField(max_length=200)
    # What the last question was narrowed to, so that the page opens the way it was left.
    options = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at", "-id"]
        indexes = [models.Index(fields=["user", "-updated_at"], name="conversation_recent")]

    def __str__(self):
        return self.title


class Message(models.Model):
    class Role(models.TextChoices):
        USER = "user"
        ASSISTANT = "assistant"

    class Status(models.TextChoices):
        RUNNING = "running"
        DONE = "done"
        STOPPED = "stopped"
        FAILED = "failed"

    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="messages")
    role = models.CharField(max_length=12, choices=Role.choices)
    content = models.TextField(blank=True)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.DONE)
    error = models.TextField(blank=True)
    # Answers only. How it was answered, the numbered sources as the model saw them, and the citation check.
    intent = models.CharField(max_length=16, blank=True)
    sources = models.JSONField(default=list)
    check_result = models.JSONField(default=dict)
    notices = models.JSONField(default=list)
    model = models.ForeignKey(LLMModel, on_delete=models.SET_NULL, null=True, related_name="+")
    model_version = models.PositiveIntegerField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return f"{self.role}: {self.content[:60]}"
