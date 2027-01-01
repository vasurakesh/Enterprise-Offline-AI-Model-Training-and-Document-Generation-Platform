from django.db import transaction
from django.db.models import Count, Q
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from pydantic import ValidationError as InvalidBody
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from ai.style.rules import catalogue
from apps.audit.service import record
from apps.documents.access import visible_documents
from apps.documents.models import Document, DocumentCategory
from apps.documents.serializers import DocumentListSerializer
from config.pagination import Pagination

from . import service, terminology
from .access import managed, manages, manages_any, visible_profiles, visible_terms
from .models import StyleProfile, StyleRule, StyleVersion, Term
from .serializers import (
    ApproveSerializer,
    CategorySuggestionSerializer,
    DocumentIdsSerializer,
    RuleChangeSerializer,
    RuleCreateSerializer,
    StyleProfileDetailSerializer,
    StyleProfileSerializer,
    StyleRuleSerializer,
    StyleVersionSerializer,
    StyleVersionSummarySerializer,
    SuggestionSerializer,
    TermSerializer,
)
from .writing import NO_STYLE, Style, StyleRequest, choose_profile

NUMBER = r"(?P<number>\d+)"
MIN_FOR_SUGGESTION = 2


class TranslateErrors:
    def handle_exception(self, exc):
        if isinstance(exc, service.StyleError):
            exc = ValidationError({"detail": str(exc)})
        return super().handle_exception(exc)


class StyleProfileViewSet(TranslateErrors, viewsets.ModelViewSet):
    """Writing styles. Everyone sees the approved ones of their area; managers also see drafts."""

    capability = "styles.manage"
    capabilities = {"list": "styles.view", "retrieve": "styles.view", "version": "styles.view"}
    http_method_names = ["get", "post", "patch", "delete"]
    queryset = StyleProfile.objects.all()
    pagination_class = None

    def get_serializer_class(self):
        return StyleProfileDetailSerializer if self.action == "retrieve" else StyleProfileSerializer

    def get_queryset(self):
        return visible_profiles(self.request.user).select_related(
            "category", "department", "approved_version"
        )

    def _editable(self) -> StyleProfile:
        profile = self.get_object()
        if not manages(self.request.user, profile.department_id):
            raise PermissionDenied("You can use this writing style, but not change it.")
        return profile

    def _form(self, serializer_class):
        form = serializer_class(data=self.request.data, context=self.get_serializer_context())
        form.is_valid(raise_exception=True)
        return form.validated_data

    def _detail(self, profile, code=status.HTTP_200_OK):
        profile = self.get_queryset().get(pk=profile.pk)
        data = StyleProfileDetailSerializer(profile, context=self.get_serializer_context()).data
        return Response(data, status=code)

    def _version_data(self, version, code=status.HTTP_200_OK):
        data = StyleVersionSerializer(version, context=self.get_serializer_context()).data
        return Response(data, status=code)

    @transaction.atomic
    def perform_create(self, serializer):
        user = self.request.user
        from_category = serializer.validated_data.pop("use_category", False)
        profile = serializer.save(created_by=user)
        record(self.request, "style.created", profile)
        if from_category:
            documents = Document.objects.filter(category=profile.category)
            if service.add_documents(profile, user, documents):
                service.request_analysis(profile, user)
                profile.refresh_from_db()

    def perform_update(self, serializer):
        self._editable()
        record(self.request, "style.updated", serializer.save())

    def perform_destroy(self, instance):
        self._editable()
        record(self.request, "style.deleted", instance)
        instance.delete()

    @extend_schema(
        responses=CategorySuggestionSerializer(many=True),
        description="Document categories that have enough documents for a writing style, but none yet.",
    )
    @action(detail=False, methods=["get"])
    def suggestions(self, request):
        user = request.user
        if not manages_any(user):
            return Response([])
        documents = service.suitable_documents(user)
        covered = managed(user, StyleProfile.objects.exclude(category=None)).values("category")
        rows = (
            DocumentCategory.objects.exclude(pk__in=covered)
            .annotate(count=Count("documents", filter=Q(documents__in=documents.values("pk"))))
            .filter(count__gte=MIN_FOR_SUGGESTION)
            .order_by("-count", "name")
        )
        data = [{"id": row.pk, "name": row.name, "documents": row.count} for row in rows]
        return Response(CategorySuggestionSerializer(data, many=True).data)

    # ------------------------------------------------------------ documents

    @extend_schema(
        request=DocumentIdsSerializer,
        responses={200: DocumentListSerializer(many=True)},
        description="The documents that show this style. POST adds documents.",
    )
    @action(detail=True, methods=["get", "post"])
    def documents(self, request, pk=None):
        profile = self._editable()
        if request.method == "POST":
            ids = self._form(DocumentIdsSerializer)["documents"]
            added = service.add_documents(profile, request.user, Document.objects.filter(pk__in=ids))
            if not added:
                raise ValidationError(
                    {"detail": "Nothing was added. Documents must have been read and be shared."}
                )
            record(request, "style.documents_added", profile, count=added)
        rows = (
            visible_documents(request.user)
            .filter(style_profiles=profile)
            .select_related("category", "department", "owner", "latest_version", "current_version")
            .order_by("title", "pk")
        )
        paginator = Pagination()
        page = paginator.paginate_queryset(rows, self.request, view=self)
        data = DocumentListSerializer(page, many=True, context=self.get_serializer_context()).data
        return paginator.get_paginated_response(data)

    @extend_schema(request=DocumentIdsSerializer, responses=StyleProfileDetailSerializer)
    @action(detail=True, methods=["post"], url_path="documents/remove")
    def remove_documents(self, request, pk=None):
        profile = self._editable()
        ids = self._form(DocumentIdsSerializer)["documents"]
        visible = visible_documents(request.user).filter(pk__in=ids).values("pk")
        count, _ = profile.entries.filter(document__in=visible).delete()
        record(request, "style.documents_removed", profile, count=count)
        return self._detail(profile)

    @extend_schema(
        request=None,
        responses=StyleProfileDetailSerializer,
        description="Adds every suitable document of the profile's category.",
    )
    @action(detail=True, methods=["post"], url_path="documents/from-category")
    def add_category(self, request, pk=None):
        profile = self._editable()
        if not profile.category_id:
            raise ValidationError({"detail": "This writing style has no document category."})
        documents = Document.objects.filter(category=profile.category_id)
        added = service.add_documents(profile, request.user, documents)
        record(request, "style.documents_added", profile, count=added)
        return self._detail(profile)

    @extend_schema(
        request=None,
        responses={202: StyleProfileDetailSerializer},
        description="Reads the documents in the background and writes the rules into a draft.",
    )
    @action(detail=True, methods=["post"])
    def analyze(self, request, pk=None):
        profile = self._editable()
        service.request_analysis(profile, request.user)
        return self._detail(profile, status.HTTP_202_ACCEPTED)

    # ------------------------------------------------------------ versions

    def _version(self, number) -> StyleVersion:
        profile = self.get_object()
        version = get_object_or_404(profile.versions.select_related("profile"), number=number)
        if version.pk != profile.approved_version_id and not manages(
            self.request.user, profile.department_id
        ):
            raise NotFound
        return version

    @extend_schema(responses=StyleVersionSummarySerializer(many=True))
    @action(detail=True, methods=["get"])
    def versions(self, request, pk=None):
        rows = (
            self._editable()
            .versions.select_related("created_by", "approved_by")
            .annotate(rule_count=Count("rules", filter=Q(rules__is_enabled=True)))
            .order_by("-number")
        )
        return Response(StyleVersionSummarySerializer(rows, many=True).data)

    @extend_schema(
        parameters=[OpenApiParameter("number", OpenApiTypes.INT, OpenApiParameter.PATH)],
        responses=StyleVersionSerializer,
    )
    @action(detail=True, methods=["get"], url_path=f"versions/{NUMBER}")
    def version(self, request, pk=None, number=None):
        return self._version_data(self._version(number))

    @extend_schema(
        parameters=[OpenApiParameter("number", OpenApiTypes.INT, OpenApiParameter.PATH)],
        responses={204: None},
        description="Discards a draft.",
    )
    @version.mapping.delete
    def discard(self, request, pk=None, number=None):
        self._editable()
        version = self._version(number)
        service.discard(version)
        record(request, "style.draft_discarded", version.profile, version=version.number)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(
        parameters=[OpenApiParameter("number", OpenApiTypes.INT, OpenApiParameter.PATH)],
        request=ApproveSerializer,
        responses=StyleVersionSerializer,
        description="Makes a draft, or an earlier version, the one that people write with.",
    )
    @action(detail=True, methods=["post"], url_path=f"versions/{NUMBER}/approve")
    def approve(self, request, pk=None, number=None):
        self._editable()
        note = self._form(ApproveSerializer)["note"]
        version = service.approve(self._version(number), request.user, note)
        record(request, "style.approved", version.profile, version=version.number)
        return self._version_data(version)

    @extend_schema(
        request=None,
        responses=StyleVersionSerializer,
        description="The open draft, or a new one with the rules of the approved version.",
    )
    @action(detail=True, methods=["post"])
    def draft(self, request, pk=None):
        return self._version_data(service.start_draft(self._editable(), request.user))

    @extend_schema(request=RuleCreateSerializer, responses={201: StyleRuleSerializer})
    @action(detail=True, methods=["post"])
    def rules(self, request, pk=None):
        """Adds a rule to the open draft."""
        profile = self._editable()
        draft = service.draft_of(profile)
        if draft is None:
            raise ValidationError({"detail": "Start a new draft first."})
        rule = service.add_rule(draft, **self._form(RuleCreateSerializer))
        data = StyleRuleSerializer(rule, context=self.get_serializer_context()).data
        return Response(data, status=status.HTTP_201_CREATED)


class StyleRuleViewSet(TranslateErrors, mixins.DestroyModelMixin, viewsets.GenericViewSet):
    """Changes the rules of a draft."""

    capability = "styles.manage"
    queryset = StyleRule.objects.all()
    serializer_class = StyleRuleSerializer

    def get_queryset(self):
        profiles = managed(self.request.user, StyleProfile.objects.all())
        return super().get_queryset().filter(version__profile__in=profiles).select_related("version")

    @extend_schema(request=RuleChangeSerializer, responses=StyleRuleSerializer)
    def partial_update(self, request, pk=None):
        form = RuleChangeSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        rule = service.change_rule(self.get_object(), **form.validated_data)
        return Response(self.get_serializer(rule).data)

    def perform_destroy(self, instance):
        service.delete_rule(instance)


class RuleKindsView(APIView):
    capability = "styles.view"

    @extend_schema(responses=OpenApiTypes.OBJECT, description="Every kind of rule, and what it can say.")
    def get(self, request):
        return Response(catalogue())


class StyleCheckView(APIView):
    capability = "styles.view"

    @extend_schema(
        request=OpenApiTypes.OBJECT,
        responses=OpenApiTypes.OBJECT,
        description="Compares a text with a writing style. No language model is used. The body is "
        '{"text": "...", "profile": null, "whole": true, "original": null}.',
    )
    def post(self, request):
        try:
            body = StyleRequest.model_validate(request.data)
        except InvalidBody as exc:
            raise ValidationError({"detail": "; ".join(item["msg"] for item in exc.errors())}) from exc
        profile, reason = choose_profile(request.user, body.text, body.profile)
        if profile is None:
            raise ValidationError(
                {"detail": "This writing style is not available." if body.profile else NO_STYLE}
            )
        return Response(Style(request.user, profile, reason).report(body.text, body.whole, body.original))


class TermViewSet(viewsets.ModelViewSet):
    """The approved terms of the organization and of departments."""

    capability = "styles.manage"
    capabilities = {"list": "styles.view", "retrieve": "styles.view"}
    http_method_names = ["get", "post", "patch", "delete"]
    queryset = Term.objects.all()
    serializer_class = TermSerializer
    pagination_class = None

    def get_queryset(self):
        return visible_terms(self.request.user).select_related("department")

    def _check(self, term):
        if not manages(self.request.user, term.department_id):
            raise PermissionDenied("This term belongs to the whole organization or to another department.")

    def perform_create(self, serializer):
        record(self.request, "term.created", serializer.save(created_by=self.request.user))

    def perform_update(self, serializer):
        self._check(serializer.instance)
        record(self.request, "term.updated", serializer.save())

    def perform_destroy(self, instance):
        self._check(instance)
        record(self.request, "term.deleted", instance)
        instance.delete()

    @extend_schema(
        parameters=[OpenApiParameter("search", OpenApiTypes.STR)],
        responses=SuggestionSerializer(many=True),
        description="Terms and abbreviations in the documents the user can open that nobody has decided on.",
    )
    @action(detail=False, methods=["get"])
    def suggestions(self, request):
        if not manages_any(request.user):
            return Response([])
        found = terminology.suggestions(request.user, request.query_params.get("search", "").strip()[:100])
        return Response(SuggestionSerializer(found, many=True).data)
