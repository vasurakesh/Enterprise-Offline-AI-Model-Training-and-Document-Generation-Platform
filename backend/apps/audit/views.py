from rest_framework import mixins, serializers, viewsets

from .models import AuditLog


class AuditLogSerializer(serializers.ModelSerializer):
    actor_name = serializers.CharField(source="actor.username", read_only=True, default=None)

    class Meta:
        model = AuditLog
        fields = [
            "id",
            "created_at",
            "actor_name",
            "action",
            "target_type",
            "target_id",
            "target_label",
            "ip_address",
            "metadata",
        ]


class AuditLogViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    capability = "audit.view"
    queryset = AuditLog.objects.select_related("actor")
    serializer_class = AuditLogSerializer

    def get_queryset(self):
        queryset = super().get_queryset()
        params = self.request.query_params
        if action := params.get("action"):
            queryset = queryset.filter(action__startswith=action)
        if actor := params.get("actor"):
            queryset = queryset.filter(actor__username__icontains=actor)
        return queryset
