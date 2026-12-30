"""Load a small DEMO list of common OPD diagnosis codes (ICD-10, WHO titles)."""

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.emr.models import DiagnosisCode

DEMO_CODES = [
    ("A01.0", "Typhoid fever"),
    ("A90", "Dengue fever [classical dengue]"),
    ("B01.9", "Varicella without complication"),
    ("B54", "Unspecified malaria"),
    ("D50.9", "Iron deficiency anaemia, unspecified"),
    ("E11.9", "Non-insulin-dependent diabetes mellitus, without complications"),
    ("H10.9", "Conjunctivitis, unspecified"),
    ("I10", "Essential (primary) hypertension"),
    ("J00", "Acute nasopharyngitis [common cold]"),
    ("J02.9", "Acute pharyngitis, unspecified"),
    ("J18.9", "Pneumonia, unspecified"),
    ("J20.9", "Acute bronchitis, unspecified"),
    ("J45.9", "Asthma, unspecified"),
    ("K29.7", "Gastritis, unspecified"),
    ("L30.9", "Dermatitis, unspecified"),
    ("M54.5", "Low back pain"),
    ("N39.0", "Urinary tract infection, site not specified"),
    ("R50.9", "Fever, unspecified"),
    ("R51", "Headache"),
    ("Z00.0", "General medical examination"),
]


class Command(BaseCommand):
    help = "Load the demo ICD-10 list (development only)."

    @transaction.atomic
    def handle(self, *args, **options):
        created = 0
        for code, title in DEMO_CODES:
            existing = DiagnosisCode.objects.filter(system=DiagnosisCode.System.ICD10, code=code).first()
            if existing is not None and existing.source == DiagnosisCode.Source.IMPORT:
                continue                       # never overwrite the real list with demo data
            _, was_created = DiagnosisCode.objects.update_or_create(
                system=DiagnosisCode.System.ICD10, code=code,
                defaults={"title": title, "source": DiagnosisCode.Source.DEMO, "is_active": True},
            )
            created += was_created
        self.stdout.write(self.style.SUCCESS(
            f"Demo ICD-10 list ready: {len(DEMO_CODES)} codes ({created} new). For development only."
        ))