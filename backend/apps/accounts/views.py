from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.db import transaction
from django.db.models import Count, ProtectedError
from django.middleware.csrf import get_token
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.audit.service import client_ip, record
from apps.monitoring.events import disconnect_user

from . import lockout
from .capabilities import SUPER_ADMIN
from .models import Department, Role, User
from .permissions import SignedIn
from .serializers import (
    ChangePasswordSerializer,
    DepartmentSerializer,
    LoginSerializer,
    MeSerializer,
    ResetPasswordSerializer,
    RoleSerializer,
    UserCreateSerializer,
    UserSerializer,
)


class CsrfView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(responses={204: None}, description="Sets the CSRF cookie the sign-in form needs.")
    def get(self, request):
        get_token(request)
        return Response(status=status.HTTP_204_NO_CONTENT)


@method_decorator(csrf_protect, name="dispatch")
class LoginView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(request=LoginSerializer, responses=MeSerializer)
    def post(self, request):
        form = LoginSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        username, ip = form.validated_data["username"], client_ip(request)
        if lockout.is_locked(username, ip):
            return Response(
                {"detail": "Too many failed attempts. Try again later."},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )
        user = authenticate(request, username=username, password=form.validated_data["password"])
        if user is None:
            lockout.record_failure(username, ip)
            record(request, "auth.login_failed", label=username)
            return Response({"detail": "Wrong username or password."}, status=status.HTTP_400_BAD_REQUEST)
        lockout.clear(username, ip)
        login(request, user)
        record(request, "auth.login", actor=user)
        return Response(MeSerializer(user).data)


class LogoutView(APIView):
    permission_classes = [SignedIn]

    @extend_schema(request=None, responses={204: None})
    def post(self, request):
        record(request, "auth.logout")
        logout(request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    permission_classes = [SignedIn]

    @extend_schema(responses=MeSerializer)
    def get(self, request):
        return Response(MeSerializer(request.user).data)


class ChangePasswordView(APIView):
    permission_classes = [SignedIn]

    @extend_schema(request=ChangePasswordSerializer, responses=MeSerializer)
    def post(self, request):
        form = ChangePasswordSerializer(data=request.data, context={"request": request})
        form.is_valid(raise_exception=True)
        user = request.user
        user.set_password(form.validated_data["new_password"])
        user.must_change_password = False
        user.save(update_fields=["password", "must_change_password"])
        update_session_auth_hash(request, user)
        record(request, "auth.password_changed")
        return Response(MeSerializer(user).data)


class RoleViewSet(viewsets.ReadOnlyModelViewSet):
    capability = "users.manage"
    queryset = Role.objects.prefetch_related("permissions")
    serializer_class = RoleSerializer
    lookup_field = "slug"
    pagination_class = None


class DepartmentViewSet(viewsets.ModelViewSet):
    capability = "users.manage"
    queryset = Department.objects.annotate(user_count=Count("users"))
    serializer_class = DepartmentSerializer
    pagination_class = None

    def perform_create(self, serializer):
        record(self.request, "department.created", serializer.save())

    def perform_update(self, serializer):
        record(self.request, "department.updated", serializer.save())

    def perform_destroy(self, instance):
        try:
            with transaction.atomic():
                record(self.request, "department.deleted", instance)
                instance.delete()
        except ProtectedError as exc:
            raise ValidationError(
                {"detail": "Move this department's users, documents and knowledge bases first."}
            ) from exc


class UserViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    """Users are deactivated, never deleted, so the audit log keeps its actors."""

    capability = "users.manage"
    queryset = User.objects.select_related("role", "department")
    serializer_class = UserSerializer

    def get_serializer_class(self):
        return UserCreateSerializer if self.action == "create" else UserSerializer

    def get_queryset(self):
        queryset = super().get_queryset()
        search = self.request.query_params.get("search")
        return queryset.filter(username__icontains=search) if search else queryset

    def perform_create(self, serializer):
        user = serializer.save()
        record(self.request, "user.created", user, role=user.role.slug)

    @transaction.atomic
    def perform_update(self, serializer):
        # Lock every active super administrator so that two requests can't each remove "the other" one.
        admins = set(
            User.objects.select_for_update()
            .filter(role__slug=SUPER_ADMIN, is_active=True)
            .order_by("pk")
            .values_list("pk", flat=True)
        )
        before = User.objects.select_related("role").get(pk=serializer.instance.pk)
        user = serializer.save()
        still_admin = user.is_active and user.role.slug == SUPER_ADMIN
        if admins == {user.pk} and not still_admin:
            raise ValidationError({"detail": "The platform needs at least one active super administrator."})
        changes = {
            name: [str(getattr(before, name)), str(getattr(user, name))]
            for name in ("role", "department", "is_active", "username", "email")
            if getattr(before, name) != getattr(user, name)
        }
        record(self.request, "user.updated", user, changes=changes)
        if "role" in changes or "is_active" in changes:
            transaction.on_commit(lambda: disconnect_user(user.pk))

    @extend_schema(request=ResetPasswordSerializer, responses={204: None})
    @action(detail=True, methods=["post"], url_path="reset-password")
    def reset_password(self, request, pk=None):
        user = self.get_object()
        form = ResetPasswordSerializer(data=request.data, context={"user": user})
        form.is_valid(raise_exception=True)
        user.set_password(form.validated_data["password"])  # also ends the user's sessions
        user.must_change_password = True
        user.save(update_fields=["password", "must_change_password"])
        record(request, "user.password_reset", user)
        disconnect_user(user.pk)
        return Response(status=status.HTTP_204_NO_CONTENT)
