import os
import shutil

from django.conf import settings
from django.db import transaction
from django.db.models import OuterRef, Subquery
from django.http import StreamingHttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.parsers import BaseParser
from rest_framework.response import Response
from rest_framework.views import APIView

from ai.ollama import OllamaError, OllamaUnavailable
from apps.audit.service import record

from . import importing, packaging, registry
from .models import LLMModel, ModelJob, ModelVersion, Upload
from .serializers import (
    CloneSerializer,
    CustomizeSerializer,
    DeleteSerializer,
    FlagSerializer,
    ImportSerializer,
    ModelDetailSerializer,
    ModelJobSerializer,
    ModelListSerializer,
    ModelVersionSerializer,
    UploadSerializer,
)
from .tasks import run_import


class OllamaProblem(APIException):
    status_code = status.HTTP_502_BAD_GATEWAY
    default_code = "ollama_error"


class TranslateErrors:
    """Turns service errors into API answers."""

    def handle_exception(self, exc):
        if isinstance(exc, registry.ModelOperationError):
            exc = ValidationError({"detail": str(exc)})
        elif isinstance(exc, OllamaUnavailable):
            exc = OllamaProblem("Ollama is not reachable. Check that it is running.")
        elif isinstance(exc, OllamaError):
            exc = OllamaProblem(f"Ollama: {exc}")
        return super().handle_exception(exc)


class ModelViewSet(
    TranslateErrors,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    capability = "models.manage"
    capabilities = {
        "list": "models.view",
        "retrieve": "models.view",
        "remove": "models.delete",
        "export": "models.export",
    }
    http_method_names = ["get", "post", "patch"]
    queryset = LLMModel.objects.all()
    pagination_class = None

    def get_serializer_class(self):
        return ModelListSerializer if self.action == "list" else ModelDetailSerializer

    def get_queryset(self):
        latest = ModelVersion.objects.filter(model=OuterRef("pk")).order_by("-number")
        queryset = (
            registry.live_models()
            .select_related("parent", "created_by")
            .annotate(version_number=Subquery(latest.values("number")[:1]))
        )
        if not self.request.user.can("models.manage"):
            queryset = queryset.filter(kind=LLMModel.Kind.RUNTIME, is_active=True)
        return queryset

    def _detail(self, model, code=status.HTTP_200_OK):
        return Response(ModelDetailSerializer(self.get_queryset().get(pk=model.pk)).data, status=code)

    def _form(self, serializer_class):
        form = serializer_class(data=self.request.data)
        form.is_valid(raise_exception=True)
        return form.validated_data

    def perform_update(self, serializer):
        record(self.request, "model.updated", serializer.save())

    @extend_schema(request=None, responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["post"])
    def sync(self, request):
        result = registry.sync_from_ollama()
        record(request, "model.synced", label="Ollama", **result)
        return Response(result)

    @extend_schema(request=CloneSerializer, responses={201: ModelDetailSerializer})
    @action(detail=True, methods=["post"])
    def clone(self, request, pk=None):
        source = self.get_object()
        model = registry.clone(source, user=request.user, **self._form(CloneSerializer))
        record(request, "model.cloned", model, source=source.name)
        return self._detail(model, status.HTTP_201_CREATED)

    @extend_schema(request=CustomizeSerializer, responses={201: ModelDetailSerializer})
    @action(detail=True, methods=["post"])
    def customize(self, request, pk=None):
        source = self.get_object()
        model = registry.customize(source, user=request.user, **self._form(CustomizeSerializer))
        record(request, "model.customized", model, source=source.name)
        return self._detail(model, status.HTTP_201_CREATED)

    @extend_schema(request=FlagSerializer, responses=ModelDetailSerializer)
    @action(detail=True, methods=["post"], url_path="active")
    def set_active(self, request, pk=None):
        value = self._form(FlagSerializer)["value"]
        model = registry.set_active(self.get_object(), value)
        record(request, "model.activated" if value else "model.deactivated", model)
        return self._detail(model)

    @extend_schema(request=None, responses=ModelDetailSerializer)
    @action(detail=True, methods=["post"], url_path="default")
    def set_default(self, request, pk=None):
        model = registry.set_default(self.get_object())
        record(request, "model.set_default", model)
        return self._detail(model)

    @extend_schema(request=FlagSerializer, responses=ModelDetailSerializer)
    @action(detail=True, methods=["post"], url_path="training-base")
    def set_training_base(self, request, pk=None):
        value = self._form(FlagSerializer)["value"]
        model = registry.set_training_base(self.get_object(), value)
        record(request, "model.training_base_changed", model, selected=value)
        return self._detail(model)

    @extend_schema(request=DeleteSerializer, responses={204: None})
    @action(detail=True, methods=["post"], url_path="delete")
    def remove(self, request, pk=None):
        model = self.get_object()
        if self._form(DeleteSerializer)["confirm_name"] != model.name:
            raise ValidationError({"confirm_name": ["Type the model's full name to confirm."]})
        registry.delete(model)
        record(request, "model.deleted", model)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(methods=["GET"], responses=ModelVersionSerializer(many=True), description="Newest first.")
    @extend_schema(
        methods=["POST"],
        request=ModelVersionSerializer,
        responses={201: ModelVersionSerializer},
        description="Saves new inference settings. Earlier versions are never changed.",
    )
    @action(detail=True, methods=["get", "post"])
    def versions(self, request, pk=None):
        model = self.get_object()
        if request.method == "GET":
            rows = model.versions.select_related("created_by")
            return Response(ModelVersionSerializer(rows, many=True).data)
        if model.kind != LLMModel.Kind.RUNTIME:
            raise registry.ModelOperationError("Only models installed in Ollama have inference settings.")
        version = registry.add_version(model, user=request.user, **self._form(ModelVersionSerializer))
        record(request, "model.configured", model, version=version.number)
        return Response(ModelVersionSerializer(version).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=None, responses={201: ModelVersionSerializer})
    @action(detail=True, methods=["post"], url_path=r"versions/(?P<number>\d+)/restore")
    def restore_version(self, request, pk=None, number=None):
        model = self.get_object()
        old = model.versions.filter(number=number).first()
        if old is None:
            raise registry.ModelOperationError("That version does not exist.")
        version = registry.add_version(
            model,
            system_prompt=old.system_prompt,
            parameters=old.parameters,
            note=f"Restored from version {old.number}",
            user=request.user,
        )
        record(request, "model.version_restored", model, restored=old.number, version=version.number)
        return Response(ModelVersionSerializer(version).data, status=status.HTTP_201_CREATED)

    @extend_schema(
        parameters=[OpenApiParameter("weights", OpenApiTypes.BOOL, description="Include weights (default).")],
        responses={(200, "application/x-tar"): OpenApiTypes.BINARY},
    )
    @action(detail=True, methods=["get"])
    def export(self, request, pk=None):
        model = self.get_object()
        include_weights = request.query_params.get("weights", "true") != "false"
        entries = packaging.package_entries(model, include_weights)
        record(request, "model.exported", model, weights=include_weights)
        filename = model.name.replace(":", "_") + ("" if include_weights else "-config") + ".tar"
        return StreamingHttpResponse(
            packaging.stream_package(entries),
            content_type="application/x-tar",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Content-Length": str(packaging.package_size(entries)),
                "X-Accel-Buffering": "no",
            },
        )


class ServerFilesView(APIView):
    capability = "models.manage"

    @extend_schema(
        responses=inline_serializer(
            "ServerFile",
            {
                "path": serializers.CharField(),
                "type": serializers.CharField(),
                "size": serializers.IntegerField(),
            },
            many=True,
        )
    )
    def get(self, request):
        return Response(importing.list_server_files())


class ModelJobViewSet(
    TranslateErrors, mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet
):
    capability = "models.manage"
    queryset = ModelJob.objects.select_related("created_by")
    serializer_class = ModelJobSerializer

    def _start(self, job):
        transaction.on_commit(lambda: run_import.delay(job.pk))

    @extend_schema(request=ImportSerializer, responses={201: ModelJobSerializer})
    @transaction.atomic
    def create(self, request):
        form = ImportSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        if path := data.get("server_path"):
            importing.resolve_server_path(path)
            source = {"server_path": path}
        else:
            ids = set(data["uploads"])
            if Upload.objects.filter(pk__in=ids, user=request.user).count() != len(ids):
                raise registry.ModelOperationError("Upload the files again.")
            source = {"uploads": [str(item) for item in ids]}
        job = ModelJob.objects.create(
            name=data["name"], description=data["description"], source=source, created_by=request.user
        )
        record(request, "model.import_started", job, label=job.name)
        self._start(job)
        return Response(ModelJobSerializer(job).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=None, responses=ModelJobSerializer)
    @action(detail=True, methods=["post"])
    @transaction.atomic
    def retry(self, request, pk=None):
        job = ModelJob.objects.select_for_update().filter(pk=self.get_object().pk).get()
        if job.status != ModelJob.Status.FAILED:
            raise registry.ModelOperationError("Only a failed import can be retried.")
        job.status, job.error, job.step, job.progress, job.finished_at = "queued", "", "", 0, None
        job.save()
        record(request, "model.import_retried", job, label=job.name)
        self._start(job)
        return Response(ModelJobSerializer(job).data)


class ChunkParser(BaseParser):
    """Hands the view the raw request body as a stream."""

    media_type = "application/octet-stream"

    def parse(self, stream, media_type=None, parser_context=None):
        return stream


class UploadViewSet(TranslateErrors, viewsets.GenericViewSet):
    """Resumable uploads: create one, send chunks in order, then name it in an import job."""

    capability = "models.manage"
    queryset = Upload.objects.all()
    serializer_class = UploadSerializer

    @property
    def max_bytes(self):
        return settings.MAX_UPLOAD_BYTES

    def get_queryset(self):
        return super().get_queryset().filter(user=self.request.user)

    def create(self, request):
        form = self.get_serializer(data=request.data)
        form.is_valid(raise_exception=True)
        size = form.validated_data["size"]
        if size > self.max_bytes:
            limit = self.max_bytes // 1024**2
            raise registry.ModelOperationError(f"The file is larger than the upload limit of {limit:,} MB.")
        settings.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(settings.UPLOAD_DIR).free < size + settings.MIN_FREE_DISK_BYTES:
            raise registry.ModelOperationError("There is not enough free disk space.")
        upload = form.save(user=request.user)
        upload.path.touch()
        return Response(UploadSerializer(upload).data, status=status.HTTP_201_CREATED)

    def retrieve(self, request, pk=None):
        return Response(UploadSerializer(self.get_object()).data)

    @extend_schema(
        request={"application/octet-stream": OpenApiTypes.BINARY},
        parameters=[OpenApiParameter("Upload-Offset", int, OpenApiParameter.HEADER, required=True)],
        responses={200: UploadSerializer, 409: UploadSerializer},
        description="Appends a chunk. Answers 409 with the expected offset when the offset is wrong.",
    )
    @action(detail=True, methods=["put"], parser_classes=[ChunkParser])
    def chunk(self, request, pk=None):
        with transaction.atomic():
            upload = self.get_queryset().select_for_update().get(pk=self.get_object().pk)
            if request.headers.get("Upload-Offset") != str(upload.received):
                return Response(UploadSerializer(upload).data, status=status.HTTP_409_CONFLICT)
            limit = min(settings.UPLOAD_CHUNK_BYTES, upload.size - upload.received)
            data = request.data.read(limit + 1) if request.data else b""
            if not data or len(data) > limit:
                raise registry.ModelOperationError(f"Send between 1 and {limit} bytes.")
            with upload.path.open("r+b") as target:
                target.seek(upload.received)
                target.write(data)
                target.flush()
                os.fsync(target.fileno())
            upload.received += len(data)
            upload.save(update_fields=["received", "updated_at"])
        return Response(UploadSerializer(upload).data)
