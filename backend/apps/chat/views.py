from drf_spectacular.utils import extend_schema
from rest_framework import viewsets

from .models import Conversation
from .serializers import ConversationDetailSerializer, ConversationSerializer


class ConversationViewSet(viewsets.ModelViewSet):
    """The user's own conversations, the most recent first."""

    capability = "models.use"
    http_method_names = ["get", "post", "patch", "delete"]
    queryset = Conversation.objects.all()

    def get_queryset(self):
        rows = super().get_queryset().filter(user=self.request.user)
        return rows.prefetch_related("messages__model") if self.action == "retrieve" else rows

    def get_serializer_class(self):
        return ConversationDetailSerializer if self.action == "retrieve" else ConversationSerializer

    def get_serializer_context(self):
        return super().get_serializer_context() | {"user": self.request.user}

    @extend_schema(responses=ConversationDetailSerializer)
    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    def perform_create(self, serializer):
        serializer.save(
            user=self.request.user, title=serializer.validated_data.get("title", "New conversation")
        )
