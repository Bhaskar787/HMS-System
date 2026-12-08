from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand

from apps.core.models import Facility, Province

ROLES = [
    "Front office",
    "Doctor",
    "Nurse",
    "Lab technologist",
    "Pathologist",
    "Radiologist",
    "Pharmacist",
    "Storekeeper / purchase",
    "Cashier / billing",
    "Insurance officer",
    "Accounts manager",
    "Hospital administrator",
    "IT administrator",
]

PROVINCES = [
    ("Koshi", "कोशी"),
    ("Madhesh", "मधेश"),
    ("Bagmati", "बागमती"),
    ("Gandaki", "गण्डकी"),
    ("Lumbini", "लुम्बिनी"),
    ("Karnali", "कर्णाली"),
    ("Sudurpashchim", "सुदूरपश्चिम"),
]


class Command(BaseCommand):
    help = "Seed the first facility, the 7 provinces and the 13 default roles (safe to re-run)."

    def handle(self, *args, **options):
        Facility.objects.get_or_create(
            code="A01", defaults={"name": "Main Hospital", "group_code": "A01"}
        )
        for name, local in PROVINCES:
            Province.objects.get_or_create(name=name, defaults={"name_local": local})
        for role in ROLES:
            Group.objects.get_or_create(name=role)
        self.stdout.write(self.style.SUCCESS("Seeded facility A01, 7 provinces, 13 roles."))
