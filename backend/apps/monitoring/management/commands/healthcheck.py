import sys

from django.core.management.base import BaseCommand

from apps.monitoring.health import run_checks


class Command(BaseCommand):
    help = "Checks every service the platform needs. Exits with 1 if a required one fails."
    requires_system_checks = []

    def handle(self, *args, **options):
        report = run_checks()
        for item in report["checks"]:
            self.stdout.write(f"{item['state'].upper():8} {item['label']:22} {item['detail']}")
        if not report["healthy"]:
            sys.exit(1)
