"""What search knows about the documents. All of it is derived from the document versions in use and can be
built again at any time. The vectors are in Qdrant, under the same ids as the passages here."""

from django.contrib.postgres.fields import ArrayField
from django.db import models

from apps.documents.models import Document, DocumentVersion


class DocumentIndex(models.Model):
    """The state of one document in the search index. Rows that are QUEUED are the work list."""

    class Status(models.TextChoices):
        QUEUED = "queued"
        RUNNING = "running"
        READY = "ready"
        FAILED = "failed"

    document = models.OneToOneField(Document, on_delete=models.CASCADE, related_name="index")
    # The version the passages come from.
    version = models.ForeignKey(DocumentVersion, on_delete=models.SET_NULL, null=True, related_name="+")
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.QUEUED, db_index=True)
    # Rises with every request, so that a run that has become outdated can't store its result.
    revision = models.PositiveIntegerField(default=1)
    error = models.TextField(blank=True)
    embedding_model = models.CharField(max_length=120, blank=True)
    passage_count = models.PositiveIntegerField(default=0)
    # The document had more passages than the limit allows.
    is_partial = models.BooleanField(default=False)
    # The document's own number and title in a form that can be compared with mentions in other documents.
    reference_key = models.CharField(max_length=120, blank=True, db_index=True)
    title_key = models.CharField(max_length=300, blank=True)
    indexed_at = models.DateTimeField(null=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.document}: {self.status}"


class Passage(models.Model):
    """A searchable part of a document. Passages with the same `group` are read together."""

    document = models.ForeignKey(Document, on_delete=models.CASCADE, related_name="passages")
    version = models.ForeignKey(DocumentVersion, on_delete=models.CASCADE, related_name="passages")
    position = models.PositiveIntegerField()
    group = models.PositiveIntegerField()
    kind = models.CharField(max_length=8)
    context = models.TextField()
    text = models.TextField()
    section = ArrayField(models.TextField(), default=list)
    page = models.PositiveIntegerField(null=True)
    page_end = models.PositiveIntegerField(null=True)
    first_block = models.PositiveIntegerField()
    last_block = models.PositiveIntegerField()
    tokens = models.PositiveIntegerField()

    class Meta:
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(fields=["version", "position"], name="unique_passage_position")
        ]
        indexes = [models.Index(fields=["version", "group"], name="passage_group")]

    def __str__(self):
        return self.text[:80]


class GraphEntity(models.Model):
    """Something several documents can share: a name, or an abbreviation with its meaning. People see an
    entity only through a document they can open. Two departments can use one abbreviation differently, so
    the meaning is part of the identity."""

    class Kind(models.TextChoices):
        NAME = "name", "Name"
        TERM = "term", "Abbreviation"

    kind = models.CharField(max_length=8, choices=Kind.choices)
    key = models.CharField(max_length=120)
    label = models.CharField(max_length=120)
    meaning = models.CharField(max_length=300, blank=True)
    passages = models.ManyToManyField(Passage, through="EntityMention", related_name="entities")

    class Meta:
        ordering = ["label"]
        constraints = [models.UniqueConstraint(fields=["kind", "key", "meaning"], name="unique_entity")]

    def __str__(self):
        return self.label


class EntityMention(models.Model):
    entity = models.ForeignKey(GraphEntity, on_delete=models.CASCADE, related_name="mentions")
    passage = models.ForeignKey(Passage, on_delete=models.CASCADE, related_name="mentions")
    count = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["entity", "passage"], name="unique_mention")]

    def __str__(self):
        return f"{self.entity} in {self.passage_id}"


class DocumentLink(models.Model):
    """A sentence in which one document mentions another.

    Which document is meant is worked out when someone asks, among the documents that person can open.
    Storing it would reveal documents, and would go stale when one is added, renamed or removed.
    """

    class Kind(models.TextChoices):
        SUPERSEDES = "supersedes", "Supersedes"
        SUPERSEDED_BY = "superseded_by", "Superseded by"
        AMENDS = "amends", "Amends"
        REFERENCES = "references", "Refers to"

    document = models.ForeignKey(Document, on_delete=models.CASCADE, related_name="links")
    passage = models.ForeignKey(Passage, on_delete=models.CASCADE, related_name="links")
    kind = models.CharField(max_length=16, choices=Kind.choices)
    # The other document as it is mentioned: its number, or the words after "supersedes".
    target = models.CharField(max_length=200)
    target_key = models.CharField(max_length=120, blank=True, db_index=True)
    target_words = models.CharField(max_length=200, blank=True)
    sentence = models.CharField(max_length=400)

    class Meta:
        ordering = ["passage__position", "id"]

    def __str__(self):
        return f"{self.document} {self.kind} {self.target}"
