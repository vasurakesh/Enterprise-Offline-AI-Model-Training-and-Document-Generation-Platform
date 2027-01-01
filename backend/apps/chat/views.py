from datetime import timedelta

from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import viewsets

from .models import Conversation, Message
from .serializers import ConversationDetailSerializer, ConversationSerializer

LONGEST_ANSWER = timedelta(hours=1)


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
        # An answer that a restart of the server cut off would otherwise look unfinished for ever.
        Message.objects.filter(
            conversation__user=request.user,
            status=Message.Status.RUNNING,
            created_at__lt=timezone.now() - LONGEST_ANSWER,
        ).update(status=Message.Status.STOPPED)
        return super().retrieve(request, *args, **kwargs)

    def perform_create(self, serializer):
        serializer.save(
            user=self.request.user, title=serializer.validated_data.get("title", "New conversation")
        )
