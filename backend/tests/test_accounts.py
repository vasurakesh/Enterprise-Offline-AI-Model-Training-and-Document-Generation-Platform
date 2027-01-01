import pytest
from rest_framework.test import APIClient

from apps.accounts.capabilities import ROLES
from apps.accounts.models import Department, User
from apps.audit.models import AuditLog

from .conftest import PASSWORD

V1 = "/api/v1"


def login(client, username, password=PASSWORD, **extra):
    return client.post(f"{V1}/auth/login/", {"username": username, "password": password}, **extra)


def test_login_logout_and_audit(make_user):
    make_user("ai_admin")
    client = APIClient()
    assert client.get(f"{V1}/auth/me/").status_code == 401
    response = login(client, "ai_admin")
    assert response.status_code == 200
    assert "models.manage" in response.data["capabilities"]
    assert "password" not in response.data
    assert client.post(f"{V1}/auth/logout/").status_code == 204
    assert client.get(f"{V1}/auth/me/").status_code == 401
    assert set(AuditLog.objects.values_list("action", flat=True)) == {"auth.login", "auth.logout"}


def test_login_needs_csrf_token(make_user):
    make_user()
    client = APIClient(enforce_csrf_checks=True)
    assert login(client, "user").status_code == 403
    client.get(f"{V1}/auth/csrf/")
    assert (
        login(client, "user", headers={"X-CSRFToken": client.cookies["csrftoken"].value}).status_code == 200
    )


def test_writes_need_csrf_token(make_user):
    client = APIClient(enforce_csrf_checks=True)
    client.force_login(make_user("super_admin"))
    assert client.post(f"{V1}/departments/", {"code": "hr", "name": "HR"}).status_code == 403


def test_lockout_after_repeated_failures(make_user, settings):
    make_user()
    client = APIClient()
    for _ in range(settings.LOGIN_MAX_FAILURES):
        assert login(client, "user", "wrong").status_code == 400
    assert login(client, "user").status_code == 429
    # Another address is not affected, so an attacker can't lock the user out everywhere.
    assert login(client, "user", headers={"X-Real-IP": "10.0.0.9"}).status_code == 200


def test_temporary_password_blocks_everything_else(make_user):
    make_user("super_admin", must_change_password=True)
    client = APIClient()
    login(client, "super_admin")
    blocked = client.get(f"{V1}/users/")
    assert blocked.status_code == 403
    assert blocked.data["detail"].code == "password_change_required"
    body = {"current_password": PASSWORD, "new_password": "short"}
    assert client.post(f"{V1}/auth/change-password/", body).status_code == 400
    body["new_password"] = "Another-Long-Phrase-77"
    assert client.post(f"{V1}/auth/change-password/", body).status_code == 200
    assert client.get(f"{V1}/users/").status_code == 200


@pytest.mark.parametrize("role", list(ROLES))
def test_role_matrix(api, ollama, role):
    allowed = set(ROLES[role][2])
    client = api(role)
    for path, capability in {
        "users/": "users.manage",
        "roles/": "users.manage",
        "departments/": "users.manage",
        "audit-log/": "audit.view",
        "health/": "system.view",
        "system/": "system.view",
        "schema/": "system.view",
        "models/": "models.view",
        "model-jobs/": "models.manage",
        "models/server-files/": "models.manage",
        "documents/": "documents.view",
        "documents/options/": "documents.view",
        "document-categories/": "documents.view",
        "knowledge-bases/": "knowledge.view",
        "dashboard/": "dashboard.view",
        "style-profiles/": "styles.view",
        "style-rule-kinds/": "styles.view",
        "style-profiles/suggestions/": "styles.manage",
        "terms/": "styles.view",
        "terms/suggestions/": "styles.manage",
    }.items():
        status = client.get(f"{V1}/{path}").status_code
        if capability in allowed:
            assert status != 403, path
        else:
            assert status == 403, path


def test_every_api_view_declares_access(db):
    """A view without a declared capability is closed, so catch a forgotten one here."""
    from django.urls import get_resolver

    from apps.accounts.permissions import HasCapability

    def walk(patterns):
        for item in patterns:
            if hasattr(item, "url_patterns"):
                yield from walk(item.url_patterns)
            else:
                yield item.callback

    for callback in walk(get_resolver().url_patterns):
        view = getattr(callback, "cls", None)
        if view and HasCapability in view.permission_classes:
            assert getattr(view, "capability", None), view.__name__


def test_create_user_checks_password_and_records(api):
    client = api("super_admin")
    body = {"username": "asha", "role": "user", "password": "asha-asha-12"}
    Department.objects.create(code="hr", name="HR")
    assert client.post(f"{V1}/users/", body | {"password": "password1234"}).status_code == 400
    response = client.post(f"{V1}/users/", body | {"password": "Long-Enough-Phrase-5"})
    assert response.status_code == 201
    assert "password" not in response.data
    assert response.data["must_change_password"] is True
    assert AuditLog.objects.get(action="user.created").target_label == "asha"


def test_last_super_admin_is_protected(api, make_user):
    client = api("super_admin")
    me = User.objects.get(username="super_admin")
    for change in ({"is_active": False}, {"role": "user"}):
        assert client.patch(f"{V1}/users/{me.pk}/", change).status_code == 400
    me.refresh_from_db()
    assert me.is_active and me.role.slug == "super_admin"
    make_user("super_admin", "second")
    assert client.patch(f"{V1}/users/{me.pk}/", {"role": "user"}).status_code == 200


def test_deactivation_and_reset_end_sessions(api, make_user):
    admin, victim = api("super_admin"), api("user")
    user = User.objects.get(username="user")
    assert victim.get(f"{V1}/auth/me/").status_code == 200
    admin.post(f"{V1}/users/{user.pk}/reset-password/", {"password": "Brand-New-Phrase-31"})
    assert victim.get(f"{V1}/auth/me/").status_code == 401
    user.refresh_from_db()
    victim.force_login(user)
    admin.patch(f"{V1}/users/{user.pk}/", {"is_active": False})
    assert victim.get(f"{V1}/auth/me/").status_code == 401


def test_department_with_users_is_kept(api, make_user):
    client = api("super_admin")
    department = Department.objects.create(code="hr", name="HR")
    make_user(username="x", department=department)
    assert client.delete(f"{V1}/departments/{department.pk}/").status_code == 400
    assert not AuditLog.objects.filter(action="department.deleted").exists()
