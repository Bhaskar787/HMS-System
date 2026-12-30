from datetime import date
import os

from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand

from apps.core.models import Facility, Province
from apps.core.tenants import get_default_tenant
from apps.identity.models import RoleAssignment, StaffProfile, User
from apps.identity.rbac import sync_rbac

DEMO_USERS = (
    ("itadmin", "IT administrator", True),
    ("doctor", "Doctor", False),
)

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
    help = "Seed facility A01, provinces, 13 roles, modules and the RBAC matrix (safe to re-run)."

    def handle(self, *args, **options):
        demo_password = os.environ.get("HMS_DEMO_PASSWORD")
        default_tenant = get_default_tenant()
        Facility.objects.get_or_create(
            code="A01", defaults={"tenant": default_tenant, "name": "Main Hospital", "group_code": "A01"}
        )
        for name, local in PROVINCES:
            Province.objects.get_or_create(name=name, defaults={"name_local": local})
        sync_rbac()
        facility = Facility.objects.get(code="A01")
        if demo_password:
            for username, role_name, is_staff in DEMO_USERS:
                user, created = User.objects.get_or_create(
                    username=username,
                    defaults={"is_staff": is_staff},
                )
                if created:
                    user.set_password(demo_password)
                    user.save()
                StaffProfile.objects.get_or_create(
                    user=user,
                    defaults={
                        "staff_code": f"DEMO-{username.upper()}",
                        "full_name": username.replace("_", " ").title(),
                        "facility": facility,
                        "status": StaffProfile.Status.ACTIVE,
                    },
                )
                group = Group.objects.get(name=role_name)
                RoleAssignment.objects.get_or_create(
                    user=user,
                    group=group,
                    facility=facility,
                    department=None,
                    valid_from=date(2026, 1, 1),
                )
        self.stdout.write(
            self.style.SUCCESS(
                "Seeded facility A01, 7 provinces, 13 roles, modules, RBAC matrix "
                "matrix. Demo users are created only when HMS_DEMO_PASSWORD is set."
            )
        )
