from django.core.management.base import BaseCommand

from apps.patients.models import PatientCategory

CATEGORIES = [
    ("GEN", "General"),
    ("STAFF", "Staff"),
    ("SENIOR", "Senior citizen"),
    ("VIP", "VIP"),
    ("GOVT", "Government scheme"),
]


class Command(BaseCommand):
    help = "Seed the default patient categories (safe to re-run)."

    def handle(self, *args, **options):
        for code, name in CATEGORIES:
            PatientCategory.objects.get_or_create(code=code, defaults={"name": name})
        self.stdout.write(self.style.SUCCESS(f"Seeded {len(CATEGORIES)} patient categories."))