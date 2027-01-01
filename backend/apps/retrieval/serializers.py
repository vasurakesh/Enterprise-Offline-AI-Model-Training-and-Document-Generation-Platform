from rest_framework import serializers

from .models import DocumentIndex, GraphEntity
from .search import Hit, Scope


class IdList(serializers.ListField):
    child = serializers.IntegerField(min_value=1)

    def __init__(self, **kwargs):
        super().__init__(max_length=100, required=False, default=list, **kwargs)


class ScopeSerializer(serializers.Serializer):
    """Ids of things the user can't see simply match nothing."""

    knowledge_bases = IdList()
    documents = IdList()
    categories = IdList()
    departments = IdList()
    date_from = serializers.DateField(required=False, allow_null=True, default=None)
    date_to = serializers.DateField(required=False, allow_null=True, default=None)

    def scope(self) -> Scope:
        return Scope(**{name: self.validated_data[name] for name in ScopeSerializer().fields})


class SearchSerializer(ScopeSerializer):
    query = serializers.CharField(max_length=1000)
    # Also follow references between documents, and shared names.
    connections = serializers.BooleanField(default=False)
    limit = serializers.IntegerField(min_value=1, max_value=40, default=15)


class DocumentCardSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    title = serializers.CharField()
    reference = serializers.CharField()


class HitSerializer(serializers.Serializer):
    passage = serializers.IntegerField(source="passage.pk")
    document = serializers.IntegerField(source="passage.document_id")
    title = serializers.CharField(source="passage.document.title")
    reference = serializers.CharField(source="passage.document.reference")
    category = serializers.CharField(source="passage.document.category.name", default=None)
    document_date = serializers.DateField(source="passage.document.document_date", allow_null=True)
    version = serializers.IntegerField(source="passage.version.number")
    kind = serializers.CharField(source="passage.kind")
    text = serializers.CharField(source="passage.text")
    section = serializers.ListField(child=serializers.CharField(), source="passage.section")
    page = serializers.IntegerField(source="passage.page", allow_null=True)
    page_end = serializers.IntegerField(source="passage.page_end", allow_null=True)
    page_kind = serializers.CharField(source="passage.version.page_kind")
    position = serializers.IntegerField(source="passage.first_block")
    relevance = serializers.SerializerMethodField()
    # Whether an answer could rest on it. The others only come nearest. Null without the reranking model.
    is_relevant = serializers.SerializerMethodField()
    found_by = serializers.ListField(child=serializers.CharField())
    via = serializers.CharField()
    superseded_by = DocumentCardSerializer(allow_null=True)

    def get_relevance(self, hit: Hit) -> float | None:
        return None if hit.relevance is None else round(hit.relevance, 4)

    def get_is_relevant(self, hit: Hit) -> bool | None:
        relevant = self.context.get("relevant")
        return None if relevant is None else hit.passage.pk in relevant


class SearchResultSerializer(serializers.Serializer):
    intent = serializers.CharField(source="plan.intent")
    queries = serializers.ListField(child=serializers.CharField(), source="plan.queries")
    searched_documents = serializers.IntegerField()
    notices = serializers.ListField(child=serializers.CharField())
    ms = serializers.IntegerField()
    hits = HitSerializer(many=True)


class EntitySerializer(serializers.ModelSerializer):
    document_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = GraphEntity
        fields = ["id", "kind", "label", "meaning", "document_count"]


class IndexStatusSerializer(serializers.ModelSerializer):
    title = serializers.CharField(source="document.title")

    class Meta:
        model = DocumentIndex
        fields = ["document", "title", "status", "error", "updated_at"]
