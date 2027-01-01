from rest_framework import serializers

from apps.documents.access import visible_documents

from .models import Conversation, Message


class MessageSerializer(serializers.ModelSerializer):
    """Needs `user` in the context. Sources the reader has lost access to since are reduced to a number."""

    sources = serializers.SerializerMethodField()
    model_name = serializers.CharField(source="model.name", read_only=True, default=None)
    check_result = serializers.DictField(read_only=True)
    notices = serializers.ListField(child=serializers.CharField(), read_only=True)

    class Meta:
        model = Message
        fields = [
            "id",
            "role",
            "content",
            "status",
            "error",
            "intent",
            "sources",
            "check_result",
            "notices",
            "model_name",
            "model_version",
            "created_at",
        ]
        read_only_fields = fields

    def _visible(self) -> set[int]:
        # Once for all messages of a conversation.
        if "visible" not in self.context:
            self.context["visible"] = set(
                visible_documents(self.context["user"]).values_list("pk", flat=True)
            )
        return self.context["visible"]

    def get_sources(self, message) -> list[dict]:
        if not message.sources:
            return []
        seen = self._visible()
        result = []
        for source in message.sources:
            if source["document"] not in seen:
                source = {"number": source["number"], "hidden": True}
            elif (newer := source["superseded_by"]) and newer["id"] not in seen:
                source = source | {"superseded_by": None}
            result.append(source)
        return result


class ConversationSerializer(serializers.ModelSerializer):
    title = serializers.CharField(max_length=200, required=False)

    class Meta:
        model = Conversation
        fields = ["id", "title", "options", "created_at", "updated_at"]
        read_only_fields = ["options", "created_at", "updated_at"]


class ConversationDetailSerializer(ConversationSerializer):
    messages = MessageSerializer(many=True, read_only=True)

    class Meta(ConversationSerializer.Meta):
        fields = [*ConversationSerializer.Meta.fields, "messages"]
