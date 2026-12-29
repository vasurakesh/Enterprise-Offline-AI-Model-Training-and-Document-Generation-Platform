from pydantic import ValidationError as PydanticValidationError
from rest_framework import serializers

from ai.parameters import InferenceParameters

from . import packaging, registry
from .models import LLMModel, ModelJob, ModelVersion, Upload


class ParametersField(serializers.JSONField):
    def to_internal_value(self, data):
        data = super().to_internal_value(data)
        if not isinstance(data, dict):
            raise serializers.ValidationError("Send an object of parameter names and values.")
        try:
            return InferenceParameters(**data).as_options()
        except PydanticValidationError as exc:
            raise serializers.ValidationError(
                [f"{'.'.join(map(str, error['loc']))}: {error['msg']}" for error in exc.errors()]
            ) from exc
        except TypeError as exc:
            raise serializers.ValidationError("Parameter names must be text.") from exc


class ModelVersionSerializer(serializers.ModelSerializer):
    created_by = serializers.CharField(source="created_by.username", read_only=True, default=None)
    parameters = ParametersField(required=False)

    class Meta:
        model = ModelVersion
        fields = ["id", "number", "digest", "system_prompt", "parameters", "note", "created_by", "created_at"]
        read_only_fields = ["number", "digest", "created_at"]


class ModelListSerializer(serializers.ModelSerializer):
    version = serializers.IntegerField(source="version_number", read_only=True, allow_null=True)
    parent_name = serializers.CharField(source="parent.name", read_only=True, default=None)
    inference_status = serializers.SerializerMethodField()
    training_status = serializers.SerializerMethodField()

    class Meta:
        model = LLMModel
        fields = [
            "id",
            "name",
            "description",
            "kind",
            "origin",
            "parent",
            "parent_name",
            "architecture",
            "parameter_size",
            "quantization",
            "context_length",
            "size_bytes",
            "digest",
            "is_active",
            "is_default",
            "is_training_base",
            "is_present",
            "version",
            "inference_status",
            "training_status",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [name for name in fields if name != "description"]

    def get_inference_status(self, model) -> str:
        return registry.compatibility_report(model)["inference"]["status"]

    def get_training_status(self, model) -> str:
        return registry.compatibility_report(model)["training"]["status"]


class ModelDetailSerializer(ModelListSerializer):
    created_by = serializers.CharField(source="created_by.username", read_only=True, default=None)
    compatibility = serializers.SerializerMethodField()
    current_version = serializers.SerializerMethodField()
    derived = serializers.SerializerMethodField()
    weights_exportable = serializers.SerializerMethodField()
    matching_checkpoints = serializers.SerializerMethodField()

    class Meta(ModelListSerializer.Meta):
        fields = [
            *ModelListSerializer.Meta.fields,
            "details",
            "created_by",
            "compatibility",
            "current_version",
            "derived",
            "weights_exportable",
            "matching_checkpoints",
        ]

    def get_compatibility(self, model) -> dict:
        return registry.compatibility_report(model)

    def get_current_version(self, model) -> dict | None:
        version = registry.current_version(model)
        return ModelVersionSerializer(version).data if version else None

    def get_derived(self, model) -> list[dict]:
        return list(model.derived.filter(deleted_at=None).values("id", "name", "origin"))

    def get_weights_exportable(self, model) -> bool:
        return packaging.weights_available(model)

    def get_matching_checkpoints(self, model) -> list[dict]:
        """Registered checkpoints of the same architecture. The same architecture does not prove
        the same base model, so an administrator still has to choose."""
        from ai.compatibility import TRAINABLE

        if model.kind != LLMModel.Kind.RUNTIME or model.architecture not in TRAINABLE:
            return []
        checkpoints = registry.live_models().filter(
            kind=LLMModel.Kind.CHECKPOINT, architecture=TRAINABLE[model.architecture][0]
        )
        return list(checkpoints.values("id", "name", "parameter_size"))


class CloneSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=161)
    description = serializers.CharField(max_length=2000, required=False, allow_blank=True, default="")


class CustomizeSerializer(CloneSerializer):
    system_prompt = serializers.CharField(max_length=50_000, required=False, allow_blank=True, default="")
    parameters = ParametersField(required=False, default=dict)


class FlagSerializer(serializers.Serializer):
    value = serializers.BooleanField()


class DeleteSerializer(serializers.Serializer):
    confirm_name = serializers.CharField(max_length=200)


class ImportSerializer(CloneSerializer):
    uploads = serializers.ListField(child=serializers.UUIDField(), required=False, max_length=500)
    server_path = serializers.CharField(max_length=1000, required=False)

    def validate_name(self, value):
        try:
            return registry.check_name(value)
        except registry.ModelOperationError as exc:
            raise serializers.ValidationError(str(exc)) from exc

    def validate(self, attrs):
        if bool(attrs.get("uploads")) == bool(attrs.get("server_path")):
            raise serializers.ValidationError("Send either uploaded files or a path in the import folder.")
        return attrs


class ModelJobSerializer(serializers.ModelSerializer):
    created_by = serializers.CharField(source="created_by.username", read_only=True)

    class Meta:
        model = ModelJob
        fields = [
            "id",
            "name",
            "status",
            "step",
            "progress",
            "error",
            "model",
            "created_by",
            "created_at",
            "finished_at",
        ]


class UploadSerializer(serializers.ModelSerializer):
    class Meta:
        model = Upload
        fields = ["id", "filename", "size", "received"]
        read_only_fields = ["received"]
        extra_kwargs = {"size": {"min_value": 1}}

    def validate_filename(self, value):
        if value.startswith(".") or any(char in value for char in "/\\\0"):
            raise serializers.ValidationError("Send a plain file name.")
        return value
