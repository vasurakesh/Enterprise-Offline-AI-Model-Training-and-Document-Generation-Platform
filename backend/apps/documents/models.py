import uuid

from django.conf import settings
from django.contrib.postgres.fields import ArrayField
from django.contrib.postgres.indexes import GinIndex
from django.db import models
from django.db.models import Q

from apps.accounts.models import Department


class Visibility(models.TextChoices):
    PRIVATE = "private", "Only the owner"
    DEPARTMENT = "department", "Department"
    ORGANIZATION = "organization", "Whole organization"


class DocumentCategory(models.Model):
    """A kind of document, such as "Official letter", with the phrases that suggest it."""

    slug = models.SlugField(max_length=60, unique=True)
    name = models.CharField(max_length=80, unique=True)
    description = models.CharField(max_length=300, blank=True)
    phrases = ArrayField(models.CharField(max_length=100), default=list, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Document(models.Model):
    """A document in the repository. The files and their content belong to its versions."""

    title = models.CharField(max_length=300)
    description = models.TextField(blank=True, max_length=2000)
    reference = models.CharField(max_length=120, blank=True)
    author = models.CharField(max_length=200, blank=True)
    document_date = models.DateField(null=True, blank=True)
    category = models.ForeignKey(
        DocumentCategory, on_delete=models.SET_NULL, null=True, blank=True, related_name="documents"
    )
    # How sure the automatic choice is, and the phrases behind it. Empty when a person chose.
    category_confidence = models.FloatField(null=True)
    category_evidence = models.JSONField(default=list)
    tags = ArrayField(models.CharField(max_length=40), default=list, blank=True)
    # Fields a person has filled in. Processing never overwrites these.
    manual_fields = ArrayField(models.CharField(max_length=30), default=list, blank=True)
    # Where the file was in an uploaded folder.
    source_path = models.CharField(max_length=1000, blank=True)

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    department = models.ForeignKey(
        Department, on_delete=models.PROTECT, null=True, blank=True, related_name="documents"
    )
    visibility = models.CharField(max_length=12, choices=Visibility.choices)
    shared_departments = models.ManyToManyField(Department, blank=True, related_name="+")

    # `current` is the newest version that was read successfully, or the one an editor went back to.
    current_version = models.ForeignKey(
        "DocumentVersion", on_delete=models.SET_NULL, null=True, related_name="+"
    )
    latest_version = models.ForeignKey(
        "DocumentVersion", on_delete=models.SET_NULL, null=True, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [GinIndex(fields=["tags"], name="document_tags")]
        constraints = [
            models.CheckConstraint(
                condition=~Q(visibility="department") | Q(department__isnull=False),
                name="department_document_has_department",
            )
        ]

    def __str__(self):
        return self.title


class DocumentVersion(models.Model):
    """One uploaded file and what was read from it. The file itself is on disk."""

    class Status(models.TextChoices):
        QUEUED = "queued"
        PROCESSING = "processing"
        READY = "ready"
        FAILED = "failed"

    document = models.ForeignKey(Document, on_delete=models.CASCADE, related_name="versions")
    number = models.PositiveIntegerField()
    note = models.CharField(max_length=300, blank=True)
    # Names the storage folder, so that a path can't be guessed from other data.
    storage_key = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    filename = models.CharField(max_length=255)
    format = models.CharField(max_length=8)
    size_bytes = models.BigIntegerField()
    sha256 = models.CharField(max_length=64, db_index=True)

    status = models.CharField(max_length=12, choices=Status.choices, default=Status.QUEUED, db_index=True)
    step = models.CharField(max_length=200, blank=True)
    progress = models.PositiveSmallIntegerField(default=0)
    error = models.TextField(blank=True)
    warnings = models.JSONField(default=list)
    force_ocr = models.BooleanField(default=False)

    page_count = models.PositiveIntegerField(null=True)
    page_kind = models.CharField(max_length=8, blank=True)
    preview_count = models.PositiveIntegerField(default=0)
    ocr_pages = models.PositiveIntegerField(default=0)
    ocr_confidence = models.FloatField(null=True)
    word_count = models.PositiveIntegerField(default=0)
    headers = models.JSONField(default=list)
    footers = models.JSONField(default=list)
    # Properties stored in the file, and details found in its text.
    metadata = models.JSONField(default=dict)

    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    processed_at = models.DateTimeField(null=True)

    class Meta:
        ordering = ["-number"]
        constraints = [
            models.UniqueConstraint(fields=["document", "number"], name="unique_document_version_number")
        ]

    def __str__(self):
        return f"{self.document} v{self.number}"

    @property
    def folder(self):
        return settings.DOCUMENT_DIR / self.storage_key.hex[:2] / self.storage_key.hex

    @property
    def path(self):
        return self.folder / f"original.{self.format}"

    @property
    def derived(self):
        """Page pictures and extracted images."""
        return self.folder / "derived"


class DocumentBlock(models.Model):
    """One heading, paragraph, list item, table or image of a version, in reading order.

    `section` holds the headings above it, so that every passage can be cited by page and section.
    """

    version = models.ForeignKey(DocumentVersion, on_delete=models.CASCADE, related_name="blocks")
    position = models.PositiveIntegerField()
    kind = models.CharField(max_length=12)
    level = models.PositiveSmallIntegerField(null=True)
    marker = models.CharField(max_length=40, blank=True)
    text = models.TextField(blank=True)
    page = models.PositiveIntegerField(null=True)
    section = ArrayField(models.TextField(), default=list)
    table = models.JSONField(null=True)
    image = models.CharField(max_length=20, blank=True)
    ocr = models.BooleanField(default=False)

    class Meta:
        ordering = ["position"]
        constraints = [models.UniqueConstraint(fields=["version", "position"], name="unique_block_position")]

    def __str__(self):
        return self.text[:80]


class KnowledgeBase(models.Model):
    """A named collection of documents. It never widens access: people see only the documents in it that
    they could open anyway."""

    class Kind(models.TextChoices):
        DEPARTMENT = "department", "Department"
        PROJECT = "project", "Project"
        CATEGORY = "category", "Document category"
        DOMAIN = "domain", "Subject area"

    name = models.CharField(max_length=120)
    description = models.TextField(blank=True, max_length=2000)
    kind = models.CharField(max_length=12, choices=Kind.choices, default=Kind.DOMAIN)
    department = models.ForeignKey(
        Department, on_delete=models.PROTECT, null=True, blank=True, related_name="knowledge_bases"
    )
    visibility = models.CharField(
        max_length=12,
        choices=[choice for choice in Visibility.choices if choice[0] != Visibility.PRIVATE],
        default=Visibility.ORGANIZATION,
    )
    shared_departments = models.ManyToManyField(Department, blank=True, related_name="+")
    documents = models.ManyToManyField(
        Document, through="KnowledgeBaseDocument", related_name="knowledge_bases"
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["department", "name"], name="unique_knowledge_base_name", nulls_distinct=False
            ),
            models.CheckConstraint(
                condition=~Q(visibility="department") | Q(department__isnull=False),
                name="department_base_has_department",
            ),
        ]

    def __str__(self):
        return self.name


class KnowledgeBaseDocument(models.Model):
    knowledge_base = models.ForeignKey(KnowledgeBase, on_delete=models.CASCADE, related_name="entries")
    document = models.ForeignKey(Document, on_delete=models.CASCADE, related_name="entries")
    added_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["knowledge_base", "document"], name="unique_base_document")
        ]

    def __str__(self):
        return f"{self.document} in {self.knowledge_base}"
