import os

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounts.capabilities import CAPABILITIES, ROLES, SUPER_ADMIN
from apps.accounts.models import Permission, Role, User


def seed_roles():
    for code, description in CAPABILITIES.items():
        Permission.objects.update_or_create(code=code, defaults={"description": description})
    Permission.objects.exclude(code__in=CAPABILITIES).delete()
    for slug, (name, description, codes) in ROLES.items():
        role, _ = Role.objects.update_or_create(
            slug=slug, defaults={"name": name, "description": description}
        )
        role.permissions.set(Permission.objects.filter(code__in=codes))


class Command(BaseCommand):
    help = "Seeds roles, and creates the first administrator from ADMIN_USERNAME and ADMIN_PASSWORD."

    @transaction.atomic
    def handle(self, *args, **options):
        seed_roles()
        if User.objects.filter(role__slug=SUPER_ADMIN).exists():
            self.stdout.write("Roles are up to date. An administrator already exists.")
            return
        username = os.environ.get("ADMIN_USERNAME", "admin")
        password = os.environ.get("ADMIN_PASSWORD")
        if not password:
            raise CommandError("Set ADMIN_PASSWORD to create the first administrator.")
        User.objects.create_superuser(username, password=password)
        self.stdout.write(f"Created administrator '{username}'. The password must change at first sign-in.")
