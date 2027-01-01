"""How the organization writes: style profiles with their rules, and the approved terms."""

from django.conf import settings
from django.contrib.postgres.fields import ArrayField
from django.db import models
from django.db.models import Q

from ai.style import rules
from apps.accounts.models import Department
from apps.documents.models import Document, DocumentCategory, DocumentVersion


class StyleProfile(models.Model):
    """The style of one kind of document. What people write with is its approved version."""

    class Analysis(models.TextChoices):
        IDLE = "idle"
        QUEUED = "queued"
        RUNNING = "running"
        FAILED = "failed"

    name = models.CharField(max_length=120)
    description = models.TextField(blank=True, max_length=2000)
    category = models.ForeignKey(
        DocumentCategory, on_delete=models.SET_NULL, null=True, blank=True, related_name="style_profiles"
    )
    # Without a department, the profile belongs to the whole organization.
    department = models.ForeignKey(
        Department, on_delete=models.PROTECT, null=True, blank=True, related_name="style_profiles"
    )
    documents = models.ManyToManyField(
        Document, through="StyleProfileDocument", related_name="style_profiles"
    )
    approved_version = models.ForeignKey(
        "StyleVersion", on_delete=models.SET_NULL, null=True, related_name="+"
    )
    analysis = models.CharField(max_length=8, choices=Analysis.choices, default=Analysis.IDLE, db_index=True)
    analysis_progress = models.PositiveSmallIntegerField(default=0)
    analysis_error = models.TextField(blank=True)
    analysis_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )
    # When the analysis was asked for, or last showed that it is alive.
    analysis_at = models.DateTimeField(null=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["department", "name"], name="unique_style_profile_name", nulls_distinct=False
            )
        ]

    def __str__(self):
        return self.name


class StyleProfileDocument(models.Model):
    """A document that shows the style."""

    profile = models.ForeignKey(StyleProfile, on_delete=models.CASCADE, related_name="entries")
    document = models.ForeignKey(Document, on_delete=models.CASCADE, related_name="style_entries")
    added_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["profile", "document"], name="unique_profile_document")
        ]

    def __str__(self):
        return f"{self.document} in {self.profile}"


class StyleVersion(models.Model):
    """One state of the rules. Only a draft can change; what was approved once stays as it was."""

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        APPROVED = "approved", "Approved"
        RETIRED = "retired", "Earlier version"

    profile = models.ForeignKey(StyleProfile, on_delete=models.CASCADE, related_name="versions")
    number = models.PositiveIntegerField()
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.DRAFT)
    note = models.CharField(max_length=300, blank=True)
    # The documents that were read: their id, version number, and how well they fit the rules, in percent.
    sources = models.JSONField(default=list)
    # Averages for people, such as the share of passive sentences.
    figures = models.JSONField(default=dict)
    notices = models.JSONField(default=list)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )
    approved_at = models.DateTimeField(null=True)

    class Meta:
        ordering = ["-number"]
        constraints = [
            models.UniqueConstraint(fields=["profile", "number"], name="unique_style_version_number"),
            models.UniqueConstraint(
                fields=["profile"], condition=Q(status="draft"), name="one_style_draft_per_profile"
            ),
        ]

    def __str__(self):
        return f"{self.profile} v{self.number}"


class StyleRule(models.Model):
    """One rule. `kind` and `value` are described in ai/style/rules.py, which also makes the wording."""

    class Origin(models.TextChoices):
        ANALYSIS = "analysis", "Found in the documents"
        PERSON = "person", "Set by a person"

    version = models.ForeignKey(StyleVersion, on_delete=models.CASCADE, related_name="rules")
    kind = models.CharField(max_length=24)
    value = models.JSONField()
    is_enabled = models.BooleanField(default=True)
    origin = models.CharField(max_length=8, choices=Origin.choices, default=Origin.ANALYSIS)
    # How many of the documents do this, of those that say something about it. 0 when a person wrote it.
    support = models.PositiveIntegerField(default=0)
    measured = models.PositiveIntegerField(default=0)
    # Places in documents that show it: document, version, position, text.
    examples = models.JSONField(default=list)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                fields=["version", "kind"], condition=~Q(kind=rules.CUSTOM), name="one_style_rule_per_kind"
            )
        ]

    def __str__(self):
        return self.text[:80]

    @property
    def text(self) -> str:
        return rules.sentence(self.kind, self.value)


class Term(models.Model):
    """A word the organization has decided on. A rejected suggestion is kept, so that it is not made again."""

    class Status(models.TextChoices):
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Not a term"

    term = models.CharField(max_length=120)
    abbreviation = models.CharField(max_length=20, blank=True)
    # Spellings and words that should not be used for it.
    avoid = ArrayField(models.CharField(max_length=120), default=list, blank=True)
    note = models.CharField(max_length=500, blank=True)
    # The same for every spelling of it; see ai/style/terms.py.
    key = models.CharField(max_length=120, db_index=True, editable=False)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.APPROVED)
    department = models.ForeignKey(
        Department, on_delete=models.PROTECT, null=True, blank=True, related_name="terms"
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["term", "id"]
        constraints = [
            models.UniqueConstraint(fields=["department", "key"], name="unique_term", nulls_distinct=False)
        ]

    def __str__(self):
        return self.term


class TermScan(models.Model):
    """Which version of a document the word groups below come from."""

    document = models.OneToOneField(Document, on_delete=models.CASCADE, related_name="term_scan")
    version = models.ForeignKey(DocumentVersion, on_delete=models.CASCADE, related_name="+")

    def __str__(self):
        return f"{self.document}: {self.version_id}"


class TermUse(models.Model):
    """A word group in a document. Suggestions are counted from these, for each person among the documents
    that person can open."""

    document = models.ForeignKey(Document, on_delete=models.CASCADE, related_name="term_uses")
    key = models.CharField(max_length=120, db_index=True)
    label = models.CharField(max_length=120)
    count = models.PositiveIntegerField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["document", "label"], name="unique_term_use")]

    def __str__(self):
        return self.label
