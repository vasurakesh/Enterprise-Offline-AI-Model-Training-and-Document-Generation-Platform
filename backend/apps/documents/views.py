import asyncio
import mimetypes
import re

from django.conf import settings
from django.db import transaction
from django.db.models import Count, F, Q
from django.http import Http404, StreamingHttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from ai.documents.formats import FORMATS
from apps.audit.service import record
from apps.model_registry.views import UploadViewSet

from . import service
from .access import (
    can_edit_document,
    can_edit_knowledge_base,
    visible_documents,
    visible_knowledge_bases,
)
from .models import Document, DocumentCategory, DocumentVersion, KnowledgeBase, KnowledgeBaseDocument
from .serializers import (
    BlockSerializer,
    BulkSerializer,
    CategorySerializer,
    DocumentCreateSerializer,
    DocumentListSerializer,
    DocumentSerializer,
    DocumentUploadSerializer,
    KnowledgeBaseDocumentsSerializer,
    KnowledgeBaseSerializer,
    NewVersionSerializer,
    OutlineSerializer,
    ReprocessSerializer,
    VersionSerializer,
    options_for,
)

Status = DocumentVersion.Status
ORDERINGS = {
    "newest": ["-created_at", "-id"],
    "oldest": ["created_at", "id"],
    "title": ["title", "id"],
    "date": [F("document_date").desc(nulls_last=True), "-id"],
}


class Conflict(ValidationError):
    status_code = status.HTTP_409_CONFLICT


class TranslateErrors:
    """Turns service errors into API answers."""

    def handle_exception(self, exc):
        if isinstance(exc, service.DuplicateDocument):
            exc = Conflict(
                {"detail": str(exc), "duplicate": {"id": exc.document.pk, "title": exc.document.title}}
            )
        elif isinstance(exc, service.DocumentError):
            exc = ValidationError({"detail": str(exc)})
        return super().handle_exception(exc)


async def _read_file(path):
    """Reads in pieces. Under ASGI, Django's own FileResponse would load the whole file first."""
    with path.open("rb") as source:
        while chunk := await asyncio.to_thread(source.read, 1024**2):
            yield chunk


def send_file(path, content_type, *, filename=None):
    if not path.is_file():
        raise Http404
    response = StreamingHttpResponse(_read_file(path), content_type=content_type)
    response["Content-Length"] = path.stat().st_size
    response["X-Content-Type-Options"] = "nosniff"
    if filename:
        # Always a download: an uploaded web page must never run in this site's name.
        from django.utils.http import content_disposition_header

        response["Content-Disposition"] = content_disposition_header(True, filename)
        response["Cache-Control"] = "no-store"
    else:
        response["Cache-Control"] = "private, max-age=300"
    return response


class DocumentUploadViewSet(UploadViewSet):
    """Resumable uploads for documents: create one, send chunks in order, then name it in a document."""

    capability = "documents.upload"
    serializer_class = DocumentUploadSerializer

    @property
    def max_bytes(self):
        return settings.MAX_DOCUMENT_BYTES


class OptionsView(APIView):
    capability = "documents.view"

    @extend_schema(responses=OpenApiTypes.OBJECT, description="Choices for the upload and edit forms.")
    def get(self, request):
        return Response(options_for(request.user))


class CategoryViewSet(viewsets.ModelViewSet):
    capability = "documents.manage_all"
    capabilities = {"list": "documents.view", "retrieve": "documents.view"}
    queryset = DocumentCategory.objects.all()
    serializer_class = CategorySerializer
    pagination_class = None

    def get_queryset(self):
        visible = visible_documents(self.request.user).values("pk")
        return (
            super()
            .get_queryset()
            .annotate(document_count=Count("documents", filter=Q(documents__in=visible)))
        )

    def perform_create(self, serializer):
        record(self.request, "category.created", serializer.save())

    def perform_update(self, serializer):
        record(self.request, "category.updated", serializer.save())

    def perform_destroy(self, instance):
        record(self.request, "category.deleted", instance)
        instance.delete()


class DocumentQuery(serializers.Serializer):
    search = serializers.CharField(required=False, max_length=200)
    status = serializers.ChoiceField(["queued", "processing", "ready", "failed", "busy"], required=False)
    # A category id, or "none".
    category = serializers.RegexField(r"^(\d+|none)$", required=False)
    department = serializers.IntegerField(required=False)
    knowledge_base = serializers.IntegerField(required=False)
    not_in_knowledge_base = serializers.IntegerField(required=False)
    tag = serializers.CharField(required=False, max_length=40)
    type = serializers.ChoiceField(sorted({item.group for item in FORMATS.values()}), required=False)
    mine = serializers.BooleanField(required=False, default=False)
    ordering = serializers.ChoiceField(list(ORDERINGS), default="newest")

    def apply(self, queryset, user):
        data = self.validated_data
        # Each word may match in a different field.
        for word in data.get("search", "").split():
            queryset = queryset.filter(
                Q(title__icontains=word)
                | Q(reference__icontains=word)
                | Q(author__icontains=word)
                | Q(source_path__icontains=word)
                | Q(latest_version__filename__icontains=word)
                | Q(tags__contains=[word.lower()])
            )
        if value := data.get("status"):
            wanted = service.BUSY if value == "busy" else [value]
            queryset = queryset.filter(latest_version__status__in=wanted)
        if value := data.get("category"):
            queryset = queryset.filter(category=None if value == "none" else int(value))
        if "department" in data:
            queryset = queryset.filter(department=data["department"])
        entries = KnowledgeBaseDocument.objects.filter(knowledge_base__in=visible_knowledge_bases(user))
        if "knowledge_base" in data:
            members = entries.filter(knowledge_base=data["knowledge_base"])
            queryset = queryset.filter(pk__in=members.values("document"))
        if "not_in_knowledge_base" in data:
            members = entries.filter(knowledge_base=data["not_in_knowledge_base"])
            queryset = queryset.exclude(pk__in=members.values("document"))
        if value := data.get("tag"):
            queryset = queryset.filter(tags__contains=[value.lower()])
        if value := data.get("type"):
            keys = [key for key, item in FORMATS.items() if item.group == value]
            queryset = queryset.filter(latest_version__format__in=keys)
        if data["mine"]:
            queryset = queryset.filter(owner=user)
        return queryset.order_by(*ORDERINGS[data["ordering"]])


class DocumentViewSet(
    TranslateErrors,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    # The capability opens the door; `access` then decides for each document.
    capability = "documents.view"
    capabilities = {"create": "documents.upload", "add_version": "documents.upload"}
    http_method_names = ["get", "post", "patch", "delete"]
    queryset = Document.objects.all()

    def get_serializer_class(self):
        return DocumentListSerializer if self.action == "list" else DocumentSerializer

    def get_queryset(self):
        queryset = visible_documents(self.request.user).select_related(
            "category", "department", "owner", "latest_version", "current_version", "index"
        )
        if self.action == "list":
            query = DocumentQuery(data=self.request.query_params)
            query.is_valid(raise_exception=True)
            return query.apply(queryset, self.request.user)
        return queryset

    def _editable(self) -> Document:
        document = self.get_object()
        if not can_edit_document(self.request.user, document):
            raise PermissionDenied("You can read this document, but not change it.")
        return document

    def _form(self, serializer_class):
        form = serializer_class(data=self.request.data, context=self.get_serializer_context())
        form.is_valid(raise_exception=True)
        return form.validated_data

    def _detail(self, document, code=status.HTTP_200_OK):
        document = self.get_queryset().get(pk=document.pk)
        return Response(DocumentSerializer(document, context=self.get_serializer_context()).data, status=code)

    def _version(self, number=None) -> DocumentVersion:
        """The requested version, or the one in use. A file that was never read has only its latest."""
        document = self.get_object()
        if number is None:
            version = document.current_version or document.latest_version
        else:
            version = document.versions.filter(number=number).first()
        if version is None:
            raise Http404
        return version

    @extend_schema(parameters=[DocumentQuery])
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @extend_schema(
        request=DocumentCreateSerializer,
        responses={201: DocumentSerializer, 409: OpenApiTypes.OBJECT},
        description="Answers 409 with `duplicate` when the same file is already in the repository.",
    )
    @transaction.atomic
    def create(self, request):
        data = self._form(DocumentCreateSerializer)
        bases = data.pop("knowledge_bases", [])
        document = service.create_document(request.user, data.pop("upload"), **data)
        for base in bases:
            KnowledgeBaseDocument.objects.create(
                knowledge_base=base, document=document, added_by=request.user
            )
        record(request, "document.uploaded", document)
        return self._detail(document, status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        self._editable()
        return super().update(request, *args, **kwargs)

    def perform_update(self, serializer):
        before = {name: str(getattr(serializer.instance, name)) for name in ("visibility", "department")}
        document = serializer.save()
        after = {name: str(getattr(document, name)) for name in before}
        changes = {name: [before[name], after[name]] for name in before if before[name] != after[name]}
        record(self.request, "document.updated", document, **({"changes": changes} if changes else {}))

    def perform_destroy(self, instance):
        document = self._editable()
        record(self.request, "document.deleted", document)
        service.delete_document(document)

    @extend_schema(request=ReprocessSerializer, responses=DocumentSerializer)
    @action(detail=True, methods=["post"])
    def reprocess(self, request, pk=None):
        """Reads the latest version again: after a failure, or with `force_ocr` for a bad text layer."""
        document = self._editable()
        options = self._form(ReprocessSerializer)
        service.reprocess(document.latest_version, **options)
        record(request, "document.reprocessed", document, **options)
        return self._detail(document)

    @extend_schema(
        request=BulkSerializer,
        responses=inline_serializer(
            "BulkResult", {"changed": serializers.IntegerField(), "skipped": serializers.IntegerField()}
        ),
        description="Skips documents the user may not change, and counts them.",
    )
    @action(detail=False, methods=["post"])
    def bulk(self, request):
        data = self._form(BulkSerializer)
        ids = set(data["documents"])
        documents = [
            item for item in self.get_queryset().filter(pk__in=ids) if can_edit_document(request.user, item)
        ]
        changed = 0
        for document in documents:
            try:
                with transaction.atomic():
                    self._apply(document, data)
                changed += 1
            except service.DocumentError:  # for example, already being processed
                continue
        return Response({"changed": changed, "skipped": len(ids) - changed})

    def _apply(self, document, data):
        name = data["action"]
        if name == "delete":
            record(self.request, "document.deleted", document)
            service.delete_document(document)
        elif name == "reprocess":
            service.reprocess(document.latest_version)
            record(self.request, "document.reprocessed", document)
        else:
            if name == "category":
                change = {"category": data["category"].pk if data["category"] else None}
            else:
                change = {"tags": list(dict.fromkeys([*document.tags, *data["tags"]]))[:30]}
            form = DocumentSerializer(
                document, data=change, partial=True, context=self.get_serializer_context()
            )
            form.is_valid(raise_exception=True)
            record(self.request, "document.updated", form.save())

    # ------------------------------------------------------------ versions

    @extend_schema(responses=VersionSerializer(many=True), description="Newest first.")
    @action(detail=True, methods=["get"], pagination_class=None)
    def versions(self, request, pk=None):
        rows = self.get_object().versions.select_related("created_by")
        return Response(VersionSerializer(rows, many=True).data)

    @extend_schema(request=NewVersionSerializer, responses={201: VersionSerializer})
    @versions.mapping.post
    def add_version(self, request, pk=None):
        document = self._editable()
        data = self._form(NewVersionSerializer)
        version = service.add_version(document, request.user, data["upload"], data["note"])
        record(request, "document.version_added", document, version=version.number)
        return Response(VersionSerializer(version).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=None, responses=DocumentSerializer)
    @action(detail=True, methods=["post"], url_path=r"versions/(?P<number>\d+)/make-current")
    def make_current(self, request, pk=None, number=None):
        document = self._editable()
        service.make_current(document, self._version(number))
        record(request, "document.version_restored", document, version=int(number))
        return self._detail(document)

    @extend_schema(responses={(200, "application/octet-stream"): OpenApiTypes.BINARY})
    @action(detail=True, methods=["get"], url_path=r"versions/(?P<number>\d+)/file")
    def file(self, request, pk=None, number=None):
        version = self._version(number)
        record(request, "document.downloaded", version.document, version=version.number)
        return send_file(version.path, "application/octet-stream", filename=version.filename)

    @extend_schema(responses={(200, "image/jpeg"): OpenApiTypes.BINARY})
    @action(detail=True, methods=["get"], url_path=r"versions/(?P<number>\d+)/pages/(?P<page>\d{1,6})")
    def page(self, request, pk=None, number=None, page=None):
        version = self._version(number)
        return send_file(version.derived / "pages" / f"{int(page):04d}.jpg", "image/jpeg")

    @extend_schema(responses={(200, "image/png"): OpenApiTypes.BINARY})
    @action(detail=True, methods=["get"], url_path=r"versions/(?P<number>\d+)/images/(?P<name>\d{4}\.png)")
    def image(self, request, pk=None, number=None, name=None):
        if not re.fullmatch(r"\d{4}\.png", name):
            raise Http404
        return send_file(self._version(number).derived / "images" / name, mimetypes.types_map[".png"])

    @extend_schema(
        parameters=[
            OpenApiParameter("in_page", int, description="Only this page, slide or sheet."),
            OpenApiParameter("search", str, description="Only blocks that contain this text."),
        ],
        responses=BlockSerializer(many=True),
    )
    @action(detail=True, methods=["get"], url_path=r"versions/(?P<number>\d+)/blocks")
    def blocks(self, request, pk=None, number=None):
        rows = self._version(number).blocks.all()
        if (page := request.query_params.get("in_page", "")).isdecimal() and len(page) < 9:
            rows = rows.filter(page=int(page))
        if search := request.query_params.get("search", "")[:200].replace("\0", ""):
            rows = rows.filter(text__icontains=search)
        return self.get_paginated_response(BlockSerializer(self.paginate_queryset(rows), many=True).data)

    @extend_schema(responses=OutlineSerializer(many=True))
    @action(detail=True, methods=["get"], url_path=r"versions/(?P<number>\d+)/outline", pagination_class=None)
    def outline(self, request, pk=None, number=None):
        rows = self._version(number).blocks.filter(kind="heading")[:1000]
        return Response(OutlineSerializer(rows, many=True).data)


class KnowledgeBaseViewSet(TranslateErrors, viewsets.ModelViewSet):
    capability = "knowledge.manage"
    capabilities = {"list": "knowledge.view", "retrieve": "knowledge.view"}
    http_method_names = ["get", "post", "patch", "delete"]
    queryset = KnowledgeBase.objects.all()
    serializer_class = KnowledgeBaseSerializer
    pagination_class = None

    def get_queryset(self):
        # Counts only what this user can open, so the number says nothing about hidden documents.
        mine = Q(documents__in=visible_documents(self.request.user).values("pk"))
        return (
            visible_knowledge_bases(self.request.user)
            .select_related("department", "created_by")
            .prefetch_related("shared_departments")
            .annotate(
                document_count=Count("documents", filter=mine),
                ready_count=Count("documents", filter=mine & Q(documents__current_version__isnull=False)),
                searchable_count=Count("documents", filter=mine & Q(documents__index__status="ready")),
            )
        )

    def _editable(self) -> KnowledgeBase:
        base = self.get_object()
        if not can_edit_knowledge_base(self.request.user, base):
            raise PermissionDenied("You can read this knowledge base, but not change it.")
        return base

    def perform_create(self, serializer):
        base = serializer.save(created_by=self.request.user)
        record(self.request, "knowledge_base.created", base)

    def update(self, request, *args, **kwargs):
        self._editable()
        return super().update(request, *args, **kwargs)

    def perform_update(self, serializer):
        record(self.request, "knowledge_base.updated", serializer.save())

    def perform_destroy(self, instance):
        base = self._editable()
        record(self.request, "knowledge_base.deleted", base)
        base.delete()

    def _documents(self):
        form = KnowledgeBaseDocumentsSerializer(data=self.request.data)
        form.is_valid(raise_exception=True)
        return visible_documents(self.request.user).filter(pk__in=form.validated_data["documents"])

    @extend_schema(request=KnowledgeBaseDocumentsSerializer, responses=KnowledgeBaseSerializer)
    @action(detail=True, methods=["post"])
    def add(self, request, pk=None):
        base = self._editable()
        rows = [
            KnowledgeBaseDocument(knowledge_base=base, document=item, added_by=request.user)
            for item in self._documents()
        ]
        before = base.entries.count()
        KnowledgeBaseDocument.objects.bulk_create(rows, ignore_conflicts=True)
        record(request, "knowledge_base.documents_added", base, count=base.entries.count() - before)
        return Response(self.get_serializer(self.get_object()).data)

    @extend_schema(request=KnowledgeBaseDocumentsSerializer, responses=KnowledgeBaseSerializer)
    @action(detail=True, methods=["post"])
    def remove(self, request, pk=None):
        base = self._editable()
        count, _ = base.entries.filter(document__in=self._documents()).delete()
        record(request, "knowledge_base.documents_removed", base, count=count)
        return Response(self.get_serializer(self.get_object()).data)
