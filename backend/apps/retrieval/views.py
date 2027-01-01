from django.db.models import Q
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import APIException
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from ai.retrieval.client import ServiceError
from ai.retrieval.planner import make_plan
from apps.audit.service import record
from apps.documents.access import visible_documents

from . import connections
from .models import DocumentIndex, GraphEntity
from .search import retrieve
from .serializers import EntitySerializer, IndexStatusSerializer, SearchResultSerializer, SearchSerializer
from .stats import index_stats


class SearchUnavailable(APIException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = "Search is not available at the moment. An administrator can check System health."


class SearchView(APIView):
    capability = "documents.view"

    @extend_schema(
        request=SearchSerializer,
        responses=SearchResultSerializer,
        description="Finds passages in the documents the user can open, by meaning and by exact words.",
    )
    def post(self, request):
        form = SearchSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        plan = make_plan(data["query"], scoped_documents=len(data["documents"]))
        try:
            result = retrieve(
                request.user, plan, form.scope(), limit=data["limit"], with_connections=data["connections"]
            )
        except ServiceError as exc:
            raise SearchUnavailable from exc
        relevant = {hit.passage.pk for hit in result.relevant()} if result.is_judged else None
        return Response(SearchResultSerializer(result, context={"relevant": relevant}).data)


class DocumentConnectionsView(APIView):
    capability = "documents.view"

    @extend_schema(
        responses=OpenApiTypes.OBJECT,
        description="References to and from a document, similar documents, and the names and terms in it.",
    )
    def get(self, request, pk):
        document = get_object_or_404(visible_documents(request.user), pk=pk)
        return Response(connections.document_connections(request.user, document))


class EntityQuery(serializers.Serializer):
    search = serializers.CharField(required=False, max_length=100)
    kind = serializers.ChoiceField(GraphEntity.Kind.choices, required=False)
    # By default only what connects documents, which means at least two of them.
    min_documents = serializers.IntegerField(required=False, min_value=1, default=2)


class EntityViewSet(viewsets.ReadOnlyModelViewSet):
    """Names and abbreviations found in the documents the user can open."""

    capability = "documents.view"
    queryset = GraphEntity.objects.all()
    serializer_class = EntitySerializer

    def get_queryset(self):
        rows = connections.visible_entities(self.request.user)
        if self.action == "list":
            query = EntityQuery(data=self.request.query_params)
            query.is_valid(raise_exception=True)
            data = query.validated_data
            rows = rows.filter(document_count__gte=data["min_documents"])
            if "kind" in data:
                rows = rows.filter(kind=data["kind"])
            if "search" in data:
                rows = rows.filter(Q(label__icontains=data["search"]) | Q(meaning__icontains=data["search"]))
        return rows.order_by("-document_count", "label", "id")

    @extend_schema(parameters=[EntityQuery])
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @extend_schema(responses=OpenApiTypes.OBJECT, description="The documents that mention it, with examples.")
    @action(detail=True, methods=["get"])
    def mentions(self, request, pk=None):
        entity = self.get_object()
        return Response(self.get_serializer(entity).data | connections.entity_detail(request.user, entity))


class IndexView(APIView):
    capability = "documents.manage_all"

    @extend_schema(responses=OpenApiTypes.OBJECT, description="The state of the search index.")
    def get(self, request):
        troubled = DocumentIndex.objects.exclude(error="").select_related("document").order_by("-updated_at")
        return Response(index_stats() | {"problems": IndexStatusSerializer(troubled[:20], many=True).data})

    @extend_schema(
        request=None,
        responses={202: None},
        description="Builds the index again from the stored documents. Search finds less until it is done.",
    )
    def post(self, request):
        from .tasks import rebuild

        rebuild.delay()
        record(request, "index.rebuilt", label="search index")
        return Response(status=status.HTTP_202_ACCEPTED)
