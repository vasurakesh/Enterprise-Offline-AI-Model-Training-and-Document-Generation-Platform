from django.conf import settings
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from ai.documents.blocks import ExtractionError
from ai.documents.formats import FORMATS, extension
from apps.accounts.models import Department
from apps.model_registry.serializers import UploadSerializer
from apps.retrieval.indexing import request_index

from .access import can_edit_document, can_edit_knowledge_base, placement_error, visible_knowledge_bases
from .models import Document, DocumentBlock, DocumentCategory, DocumentVersion, KnowledgeBase

MAX_BULK = 500


class DocumentUploadSerializer(UploadSerializer):
    def validate_filename(self, value):
        value = super().validate_filename(value)
        try:
            extension(value)
        except ExtractionError as exc:
            raise serializers.ValidationError(str(exc)) from exc
        return value


class CategorySerializer(serializers.ModelSerializer):
    document_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = DocumentCategory
        fields = ["id", "slug", "name", "description", "phrases", "document_count"]

    def validate_phrases(self, value):
        return list(dict.fromkeys(" ".join(item.lower().split()) for item in value if item.strip()))


class TagsField(serializers.ListField):
    child = serializers.CharField(max_length=40)

    def __init__(self, **kwargs):
        super().__init__(max_length=30, **kwargs)

    def to_internal_value(self, data):
        return list(dict.fromkeys(" ".join(tag.lower().split()) for tag in super().to_internal_value(data)))


class VersionSerializer(serializers.ModelSerializer):
    created_by = serializers.CharField(source="created_by.username", read_only=True)
    format_label = serializers.SerializerMethodField()

    class Meta:
        model = DocumentVersion
        fields = [
            "id",
            "number",
            "note",
            "filename",
            "format",
            "format_label",
            "size_bytes",
            "sha256",
            "status",
            "step",
            "progress",
            "error",
            "warnings",
            "page_count",
            "page_kind",
            "preview_count",
            "ocr_pages",
            "ocr_confidence",
            "word_count",
            "headers",
            "footers",
            "metadata",
            "created_by",
            "created_at",
            "processed_at",
        ]
        read_only_fields = fields

    def get_format_label(self, version) -> str:
        return FORMATS[version.format].label


class VersionSummarySerializer(VersionSerializer):
    class Meta(VersionSerializer.Meta):
        fields = [
            "number",
            "filename",
            "format",
            "format_label",
            "size_bytes",
            "status",
            "step",
            "progress",
            "error",
            "page_count",
            "page_kind",
            "ocr_pages",
        ]
        read_only_fields = fields


class PlacementMixin:
    """Checks where the user may put something."""

    placement_code = ""

    def check_placement(self, attrs):
        old = self.instance
        value = lambda name, default: attrs.get(name, getattr(old, name) if old else default)  # noqa: E731
        if "shared_departments" in attrs:
            shared = attrs["shared_departments"]
        else:
            shared = list(old.shared_departments.all()) if old else []
        visibility, department = value("visibility", None), value("department", None)
        if visibility != "department" and "shared_departments" not in attrs and shared:
            shared = attrs["shared_departments"] = []  # sharing ends with department visibility
        touched = {"visibility", "department", "shared_departments"} & set(attrs)
        if touched or old is None:
            error = placement_error(
                self.context["request"].user, self.placement_code, visibility, department, shared
            )
            if error:
                raise serializers.ValidationError({"visibility": [error]})
        return attrs


class DocumentListSerializer(serializers.ModelSerializer):
    category_name = serializers.CharField(source="category.name", read_only=True, default=None)
    department_name = serializers.CharField(source="department.name", read_only=True, default=None)
    owner = serializers.CharField(source="owner.username", read_only=True)
    latest = VersionSummarySerializer(source="latest_version", read_only=True)
    current = serializers.IntegerField(source="current_version.number", read_only=True, default=None)
    can_edit = serializers.SerializerMethodField()

    class Meta:
        model = Document
        fields = [
            "id",
            "title",
            "reference",
            "author",
            "document_date",
            "category",
            "category_name",
            "category_confidence",
            "tags",
            "source_path",
            "owner",
            "department",
            "department_name",
            "visibility",
            "latest",
            "current",
            "can_edit",
            "created_at",
            "updated_at",
        ]

    def get_can_edit(self, document) -> bool:
        return can_edit_document(self.context["request"].user, document)


class DocumentSerializer(PlacementMixin, DocumentListSerializer):
    placement_code = "documents.manage"
    tags = TagsField(required=False)
    shared_departments = serializers.PrimaryKeyRelatedField(
        many=True, queryset=Department.objects.all(), required=False
    )
    shared_department_names = serializers.SerializerMethodField()
    knowledge_bases = serializers.SerializerMethodField()
    search_index = serializers.SerializerMethodField()

    class Meta(DocumentListSerializer.Meta):
        fields = [
            *DocumentListSerializer.Meta.fields,
            "description",
            "category_evidence",
            "manual_fields",
            "shared_departments",
            "shared_department_names",
            "knowledge_bases",
            "search_index",
        ]
        read_only_fields = [
            "category_confidence",
            "category_evidence",
            "manual_fields",
            "source_path",
            "created_at",
            "updated_at",
        ]

    def get_shared_department_names(self, document) -> list[str]:
        return [item.name for item in document.shared_departments.all()]

    @extend_schema_field(serializers.ListField(child=serializers.DictField()))
    def get_knowledge_bases(self, document):
        bases = visible_knowledge_bases(self.context["request"].user).filter(documents=document)
        return [{"id": base.pk, "name": base.name} for base in bases]

    @extend_schema_field(serializers.DictField(allow_null=True))
    def get_search_index(self, document):
        index = getattr(document, "index", None)
        if index is None:
            return None
        return {
            "status": index.status,
            "error": index.error,
            "passages": index.passage_count,
            "is_partial": index.is_partial,
        }

    def validate(self, attrs):
        return self.check_placement(attrs)

    def update(self, document, validated_data):
        # What a person fills in, processing leaves alone. Emptying a field hands it back.
        manual = set(document.manual_fields)
        for name in ("category", "reference", "author", "document_date"):
            if name in validated_data and validated_data[name] != getattr(document, name):
                (manual.add if validated_data[name] or name == "category" else manual.discard)(name)
                if name == "category":
                    document.category_confidence, document.category_evidence = None, []
        document.manual_fields = sorted(manual)
        before = (document.title, document.reference)
        document = super().update(document, validated_data)
        # Both are part of every passage, and other documents refer to them.
        if before != (document.title, document.reference) and document.current_version_id:
            request_index(document.pk)
        return document


class DocumentCreateSerializer(PlacementMixin, serializers.ModelSerializer):
    placement_code = "documents.manage"
    upload = serializers.UUIDField()
    allow_duplicate = serializers.BooleanField(default=False)
    tags = TagsField(required=False)
    title = serializers.CharField(max_length=300, required=False, allow_blank=True)
    shared_departments = serializers.PrimaryKeyRelatedField(
        many=True, queryset=Department.objects.all(), required=False
    )
    knowledge_bases = serializers.PrimaryKeyRelatedField(
        many=True, queryset=KnowledgeBase.objects.all(), required=False
    )

    class Meta:
        model = Document
        fields = [
            "upload",
            "allow_duplicate",
            "title",
            "description",
            "category",
            "tags",
            "source_path",
            "department",
            "visibility",
            "shared_departments",
            "knowledge_bases",
        ]

    def validate_knowledge_bases(self, bases):
        user = self.context["request"].user
        visible = set(visible_knowledge_bases(user).values_list("pk", flat=True))
        for base in bases:
            if base.pk not in visible or not can_edit_knowledge_base(user, base):
                raise serializers.ValidationError("You can't add documents to this knowledge base.")
        return bases

    def validate(self, attrs):
        return self.check_placement(attrs)


class NewVersionSerializer(serializers.Serializer):
    upload = serializers.UUIDField()
    note = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class ReprocessSerializer(serializers.Serializer):
    force_ocr = serializers.BooleanField(default=False)


class BulkSerializer(serializers.Serializer):
    documents = serializers.ListField(child=serializers.IntegerField(), min_length=1, max_length=MAX_BULK)
    action = serializers.ChoiceField(["category", "tag", "reprocess", "delete"])
    category = serializers.PrimaryKeyRelatedField(
        queryset=DocumentCategory.objects.all(), required=False, allow_null=True
    )
    tags = TagsField(required=False)

    def validate(self, attrs):
        needed = {"category": "category", "tag": "tags"}.get(attrs["action"])
        if needed and needed not in attrs:
            raise serializers.ValidationError({needed: ["This field is required."]})
        return attrs


class BlockSerializer(serializers.ModelSerializer):
    class Meta:
        model = DocumentBlock
        fields = ["position", "kind", "level", "marker", "text", "page", "section", "table", "image", "ocr"]


class OutlineSerializer(serializers.ModelSerializer):
    class Meta:
        model = DocumentBlock
        fields = ["position", "level", "marker", "text", "page"]


class KnowledgeBaseSerializer(PlacementMixin, serializers.ModelSerializer):
    placement_code = "knowledge.manage"
    department_name = serializers.CharField(source="department.name", read_only=True, default=None)
    shared_departments = serializers.PrimaryKeyRelatedField(
        many=True, queryset=Department.objects.all(), required=False
    )
    created_by = serializers.CharField(source="created_by.username", read_only=True)
    document_count = serializers.IntegerField(read_only=True, default=0)
    ready_count = serializers.IntegerField(read_only=True, default=0)
    searchable_count = serializers.IntegerField(read_only=True, default=0)
    can_edit = serializers.SerializerMethodField()

    class Meta:
        model = KnowledgeBase
        fields = [
            "id",
            "name",
            "description",
            "kind",
            "department",
            "department_name",
            "visibility",
            "shared_departments",
            "document_count",
            "ready_count",
            "searchable_count",
            "can_edit",
            "created_by",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["created_at", "updated_at"]
        validators = []  # the name is checked below, with a clearer message

    def get_can_edit(self, base) -> bool:
        return can_edit_knowledge_base(self.context["request"].user, base)

    def validate(self, attrs):
        attrs = self.check_placement(attrs)
        old = self.instance
        user = self.context["request"].user
        department = attrs.get("department", old.department if old else None)
        if department is None and not user.can("documents.manage_all"):
            raise serializers.ValidationError({"department": ["Choose your department."]})
        name = attrs.get("name", old.name if old else None)
        taken = KnowledgeBase.objects.filter(name__iexact=name, department=department)
        if taken.exclude(pk=old.pk if old else None).exists():
            raise serializers.ValidationError({"name": ["A knowledge base with this name already exists."]})
        return attrs


class KnowledgeBaseDocumentsSerializer(serializers.Serializer):
    documents = serializers.ListField(child=serializers.IntegerField(), min_length=1, max_length=MAX_BULK)


def options_for(user) -> dict:
    """What the upload and edit forms offer this user."""
    everything = user.can("documents.manage_all")
    manager = everything or (user.can("documents.manage") and user.department_id is not None)
    departments = Department.objects.all() if manager else Department.objects.filter(pk=user.department_id)
    bases = [base for base in visible_knowledge_bases(user) if can_edit_knowledge_base(user, base)]
    return {
        # Every department can be shared with, but only these can own a document.
        "departments": list(departments.values("id", "name")),
        "own_departments": [item.pk for item in departments if everything or item.pk == user.department_id],
        "visibilities": [
            *(["private"]),
            *(["department"] if everything or user.department_id else []),
            *(["organization"] if manager else []),
        ],
        "can_share": manager,
        "knowledge_bases": [{"id": base.pk, "name": base.name} for base in bases],
        "extensions": [f".{key}" for key in FORMATS] + [".jpeg", ".tif", ".htm", ".markdown"],
        "max_bytes": settings.MAX_DOCUMENT_BYTES,
    }
