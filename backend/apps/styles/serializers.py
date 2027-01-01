from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from ai.style import rules as catalogue
from ai.style.terms import term_key
from apps.accounts.models import Department
from apps.documents.access import visible_documents
from apps.documents.models import Visibility
from apps.documents.serializers import MAX_BULK

from .access import manages
from .models import StyleProfile, StyleRule, StyleVersion, Term
from .service import draft_of, suitable_documents


class DepartmentMixin:
    """Checks for which department somebody may manage styles and terms."""

    def check_department(self, attrs):
        user, old = self.context["request"].user, self.instance
        department = attrs.get("department", old.department if old else None)
        if not manages(user, department.pk if department else None):
            message = (
                "Choose your own department." if user.department_id else "You don't belong to a department."
            )
            raise serializers.ValidationError({"department": [message]})
        return department


class StyleProfileSerializer(DepartmentMixin, serializers.ModelSerializer):
    category_name = serializers.CharField(source="category.name", read_only=True, default=None)
    department_name = serializers.CharField(source="department.name", read_only=True, default=None)
    department = serializers.PrimaryKeyRelatedField(
        queryset=Department.objects.all(), allow_null=True, required=False
    )
    approved = serializers.IntegerField(source="approved_version.number", read_only=True, default=None)
    approved_at = serializers.DateTimeField(
        source="approved_version.approved_at", read_only=True, default=None
    )
    document_count = serializers.SerializerMethodField()
    draft = serializers.SerializerMethodField()
    can_edit = serializers.SerializerMethodField()
    # When creating: start with every suitable document of the category, and analyze them.
    use_category = serializers.BooleanField(write_only=True, default=False)

    class Meta:
        model = StyleProfile
        fields = [
            "id",
            "name",
            "description",
            "category",
            "category_name",
            "department",
            "department_name",
            "approved",
            "approved_at",
            "document_count",
            "draft",
            "can_edit",
            "analysis",
            "analysis_progress",
            "analysis_error",
            "use_category",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["analysis", "analysis_progress", "analysis_error", "created_at", "updated_at"]
        validators = []  # the name is checked below, with a clearer message

    def _edits(self, profile) -> bool:
        return manages(self.context["request"].user, profile.department_id)

    def get_can_edit(self, profile) -> bool:
        return self._edits(profile)

    def get_document_count(self, profile) -> int:
        """Of those the reader can open."""
        return visible_documents(self.context["request"].user).filter(style_profiles=profile).count()

    def get_draft(self, profile) -> int | None:
        draft = draft_of(profile) if self._edits(profile) else None
        return draft.number if draft else None

    def validate(self, attrs):
        department = self.check_department(attrs)
        name = attrs.get("name", self.instance.name if self.instance else None)
        taken = StyleProfile.objects.filter(name__iexact=name, department=department)
        if taken.exclude(pk=self.instance.pk if self.instance else None).exists():
            raise serializers.ValidationError({"name": ["A writing style with this name already exists."]})
        if attrs.get("use_category") and not attrs.get("category"):
            raise serializers.ValidationError({"category": ["Choose a category."]})
        return attrs

    def update(self, instance, validated_data):
        validated_data.pop("use_category", None)
        return super().update(instance, validated_data)


class StyleProfileDetailSerializer(StyleProfileSerializer):
    unassigned = serializers.SerializerMethodField()
    restricted = serializers.SerializerMethodField()

    class Meta(StyleProfileSerializer.Meta):
        fields = [*StyleProfileSerializer.Meta.fields, "unassigned", "restricted"]

    def get_unassigned(self, profile) -> int:
        """Suitable documents of the category that are not part of the profile yet."""
        if not profile.category_id or not self._edits(profile):
            return 0
        documents = suitable_documents(self.context["request"].user).filter(category=profile.category_id)
        return documents.exclude(style_profiles=profile).count()

    def get_restricted(self, profile) -> int:
        """Documents that not everybody who uses the style can open. Their wording can show in the rules."""
        if not self._edits(profile):
            return 0
        documents = visible_documents(self.context["request"].user).filter(style_profiles=profile)
        documents = documents.exclude(visibility=Visibility.ORGANIZATION)
        if profile.department_id:
            documents = documents.exclude(visibility=Visibility.DEPARTMENT, department=profile.department_id)
        return documents.count()


class VisibleMixin:
    """Titles of the documents the reader can open, once for all rules."""

    def _titles(self) -> dict[int, str]:
        if "titles" not in self.context:
            user = self.context["request"].user
            self.context["titles"] = dict(visible_documents(user).values_list("pk", "title"))
        return self.context["titles"]


class StyleRuleSerializer(VisibleMixin, serializers.ModelSerializer):
    kind = serializers.ChoiceField(catalogue.KIND_CHOICES)
    value = serializers.JSONField()
    text = serializers.CharField(read_only=True)
    label = serializers.SerializerMethodField()
    group = serializers.SerializerMethodField()
    examples = serializers.SerializerMethodField()

    class Meta:
        model = StyleRule
        fields = [
            "id",
            "kind",
            "label",
            "group",
            "value",
            "text",
            "is_enabled",
            "origin",
            "support",
            "measured",
            "examples",
        ]
        read_only_fields = ["origin", "support", "measured"]

    def get_label(self, rule) -> str:
        return catalogue.KINDS[rule.kind].label

    def get_group(self, rule) -> str:
        return catalogue.KINDS[rule.kind].group

    @extend_schema_field(serializers.ListField(child=serializers.DictField()))
    def get_examples(self, rule):
        titles = self._titles()
        return [
            item | {"title": titles[item["document"]]} for item in rule.examples if item["document"] in titles
        ]


class StyleVersionSummarySerializer(serializers.ModelSerializer):
    created_by = serializers.CharField(source="created_by.username", read_only=True)
    approved_by = serializers.CharField(source="approved_by.username", read_only=True, default=None)
    rule_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = StyleVersion
        fields = [
            "number",
            "status",
            "note",
            "rule_count",
            "created_by",
            "created_at",
            "approved_by",
            "approved_at",
        ]
        read_only_fields = fields


class StyleVersionSerializer(VisibleMixin, StyleVersionSummarySerializer):
    profile = serializers.IntegerField(source="profile_id", read_only=True)
    profile_name = serializers.CharField(source="profile.name", read_only=True)
    rule_count = None
    rules = serializers.SerializerMethodField()
    sources = serializers.SerializerMethodField()

    class Meta(StyleVersionSummarySerializer.Meta):
        fields = [
            "profile",
            "profile_name",
            *[name for name in StyleVersionSummarySerializer.Meta.fields if name != "rule_count"],
            "rules",
            "sources",
            "figures",
            "notices",
        ]
        read_only_fields = fields

    @extend_schema_field(StyleRuleSerializer(many=True))
    def get_rules(self, version):
        self._titles()  # shared with the rules through the context
        rows = sorted(version.rules.all(), key=lambda rule: (catalogue.ORDER[rule.kind], rule.pk))
        return StyleRuleSerializer(rows, many=True, context=self.context).data

    @extend_schema_field(serializers.ListField(child=serializers.DictField()))
    def get_sources(self, version):
        titles = self._titles()
        return [
            item | {"title": titles[item["document"]]}
            for item in version.sources
            if item["document"] in titles
        ]


class RuleChangeSerializer(serializers.Serializer):
    value = serializers.JSONField(required=False)
    is_enabled = serializers.BooleanField(required=False)


class RuleCreateSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(catalogue.KIND_CHOICES)
    value = serializers.JSONField()


class ApproveSerializer(serializers.Serializer):
    note = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class DocumentIdsSerializer(serializers.Serializer):
    documents = serializers.ListField(child=serializers.IntegerField(), min_length=1, max_length=MAX_BULK)


class TermSerializer(DepartmentMixin, serializers.ModelSerializer):
    department = serializers.PrimaryKeyRelatedField(
        queryset=Department.objects.all(), allow_null=True, required=False
    )
    department_name = serializers.CharField(source="department.name", read_only=True, default=None)
    avoid = serializers.ListField(
        child=serializers.CharField(max_length=120), max_length=20, required=False, default=list
    )
    can_edit = serializers.SerializerMethodField()

    class Meta:
        model = Term
        fields = [
            "id",
            "term",
            "abbreviation",
            "avoid",
            "note",
            "status",
            "department",
            "department_name",
            "can_edit",
            "updated_at",
        ]
        read_only_fields = ["updated_at"]
        validators = []

    def get_can_edit(self, term) -> bool:
        return manages(self.context["request"].user, term.department_id)

    def validate_term(self, value):
        value = " ".join(value.split())
        if not term_key(value):
            raise serializers.ValidationError("Write a word.")
        return value

    def validate(self, attrs):
        department = self.check_department(attrs)
        old = self.instance
        if "term" in attrs:
            attrs["key"] = term_key(attrs["term"])[:120]
        key = attrs.get("key", old.key if old else None)
        same = Term.objects.filter(department=department, key=key).exclude(pk=old.pk if old else None).first()
        if same and (old or same.status == Term.Status.APPROVED):
            raise serializers.ValidationError({"term": [f"“{same.term}” is already in the list."]})
        self.replaces = same  # a rejected suggestion that somebody now wants after all
        if "avoid" in attrs or "term" in attrs:
            term = attrs.get("term", old.term if old else "")
            avoid = attrs.get("avoid", old.avoid if old else [])
            attrs["avoid"] = list(dict.fromkeys(" ".join(item.split()) for item in avoid if item.strip()))
            if term in attrs["avoid"]:
                raise serializers.ValidationError({"avoid": ["The term itself can't be avoided."]})
        return attrs

    def create(self, validated_data):
        if self.replaces:
            self.replaces.delete()
        return super().create(validated_data)


class SuggestionSerializer(serializers.Serializer):
    term = serializers.CharField()
    abbreviation = serializers.CharField(allow_blank=True)
    avoid = serializers.ListField(child=serializers.CharField())
    documents = serializers.IntegerField()
    uses = serializers.IntegerField()


class CategorySuggestionSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    documents = serializers.IntegerField()
