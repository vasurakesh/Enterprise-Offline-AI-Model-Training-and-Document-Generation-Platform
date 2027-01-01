from django.http import JsonResponse
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.documents.stats import document_stats
from apps.retrieval.stats import index_stats

from . import dashboard
from .health import run_checks
from .models import SystemSample
from .serializers import SystemSampleSerializer


def live(request):
    """Tells Docker the web process answers. Deliberately says nothing else."""
    return JsonResponse({"status": "ok"})


class HealthView(APIView):
    capability = "system.view"

    @extend_schema(responses=OpenApiTypes.OBJECT)
    def get(self, request):
        report = run_checks()
        code = status.HTTP_200_OK if report["healthy"] else status.HTTP_503_SERVICE_UNAVAILABLE
        return Response(report, status=code)


class DashboardQuery(serializers.Serializer):
    range = serializers.ChoiceField(choices=list(dashboard.RANGES), default="7d")
    model = serializers.IntegerField(required=False, min_value=1)


class DashboardView(APIView):
    capability = "dashboard.view"

    @extend_schema(parameters=[DashboardQuery], responses=OpenApiTypes.OBJECT)
    def get(self, request):
        query = DashboardQuery(data=request.query_params)
        query.is_valid(raise_exception=True)
        since = timezone.now() - dashboard.RANGES[query.validated_data["range"]]
        data = {
            "default_model": dashboard.default_model(),
            "activity": dashboard.recent_activity(request.user),
            "planned": dashboard.PLANNED,
        }
        if request.user.can("documents.view"):
            data["documents"] = document_stats(request.user)
        # Platform-wide usage is for administrators.
        if request.user.can("system.view"):
            data |= {
                "search_index": index_stats(),
                "models": dashboard.model_counts(),
                "imports": dashboard.import_stats(since),
                "inference": dashboard.inference_stats(since, query.validated_data.get("model")),
            }
        return Response(data)


class SystemView(APIView):
    capability = "system.view"

    @extend_schema(
        parameters=[OpenApiParameter("range", enum=list(dashboard.SYSTEM_RANGES))],
        responses=OpenApiTypes.OBJECT,
    )
    def get(self, request):
        name = request.query_params.get("range", "1h")
        if name not in dashboard.SYSTEM_RANGES:
            name = "1h"
        latest = SystemSample.objects.first()
        return Response(
            {
                "latest": SystemSampleSerializer(latest).data if latest else None,
                "history": dashboard.system_history(name),
            }
        )
