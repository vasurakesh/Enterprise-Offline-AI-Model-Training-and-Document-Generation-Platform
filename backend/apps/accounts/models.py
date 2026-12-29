from functools import cached_property

from django.contrib.auth.models import AbstractUser, UserManager
from django.db import models

from .capabilities import SUPER_ADMIN


class Permission(models.Model):
    code = models.CharField(max_length=64, unique=True)
    description = models.CharField(max_length=200)

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return self.code


class Role(models.Model):
    slug = models.SlugField(max_length=40, unique=True)
    name = models.CharField(max_length=80)
    description = models.CharField(max_length=200, blank=True)
    permissions = models.ManyToManyField(Permission, related_name="roles")

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return self.name


class Department(models.Model):
    code = models.SlugField(max_length=40, unique=True)
    name = models.CharField(max_length=120, unique=True)
    description = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class PlatformUserManager(UserManager):
    def create_superuser(self, username, email=None, password=None, **extra):
        extra.setdefault("role", Role.objects.get(slug=SUPER_ADMIN))
        return super().create_superuser(username, email, password, **extra)


class User(AbstractUser):
    """A platform user. Access is decided only by `role`, never by Django's is_superuser flag."""

    role = models.ForeignKey(Role, on_delete=models.PROTECT, related_name="users")
    department = models.ForeignKey(
        Department, on_delete=models.PROTECT, related_name="users", null=True, blank=True
    )
    must_change_password = models.BooleanField(default=True)

    objects = PlatformUserManager()

    class Meta:
        ordering = ["username"]

    @cached_property
    def capabilities(self) -> set[str]:
        return set(self.role.permissions.values_list("code", flat=True))

    def can(self, code: str) -> bool:
        return self.is_active and code in self.capabilities
