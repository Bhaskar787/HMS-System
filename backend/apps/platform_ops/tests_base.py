"""Shared test fixture helpers for Phase 4 platform_ops tests."""
from datetime import date

from django.contrib.auth.models import Group
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import Department, Facility
from apps.core.modules import set_module_enabled
from apps.core.tenants import onboard_tenant
from apps.emr import services as emr
from apps.emr.models import Encounter
from apps.identity.models import PractitionerProfile, RoleAssignment, StaffProfile, User
from apps.identity.rbac import sync_rbac
from apps.patients.models import Patient


class PlatformBaseTestCase(TestCase):
    def setUp(self):
        super().setUp()
        sync_rbac()
        self.tenant, self.facility = onboard_tenant(
            slug="plat-hosp",
            name="Platform Hospital",
            plan_code="enterprise",
            facility_code="P01",
            facility_name="Platform Main",
        )
        self.other_facility = Facility.objects.create(
            tenant=self.tenant, code="P02", name="Platform Branch", group_code="P01", is_active=True
        )
        self.other_tenant, self.foreign_facility = onboard_tenant(
            slug="foreign-hosp",
            name="Foreign Hospital",
            plan_code="enterprise",
            facility_code="F01",
            facility_name="Foreign Main",
        )
        from apps.core.modules import ensure_facility_modules

        ensure_facility_modules(self.other_facility)
        for mod in ("outbox", "edge", "fhir", "ai_pilots", "emr", "ipd", "pharmacy", "stores", "billing"):
            set_module_enabled(self.facility, mod, True)
            set_module_enabled(self.other_facility, mod, True)
            set_module_enabled(self.foreign_facility, mod, True)

        self.dept = Department.objects.create(
            tenant=self.tenant, facility=self.facility, code="MED", name="General Medicine"
        )
        self.other_dept = Department.objects.create(
            tenant=self.tenant, facility=self.other_facility, code="MED", name="General Medicine"
        )

        self.it_admin = self._make_staff("it_plat", "IT administrator", self.facility)
        self.hosp_admin = self._make_staff("ha_plat", "Hospital administrator", self.facility)
        self.doctor_user = self._make_staff("doc_plat", "Doctor", self.facility)
        self.doctor = PractitionerProfile.objects.create(
            staff=self.doctor_user.staff_profile,
            specialty="Internal Medicine",
            council=PractitionerProfile.Council.NMC,
            registration_no="NMC-4001",
        )
        self.nurse_user = self._make_staff("nurse_plat", "Nurse", self.facility)
        self.lab_tech = self._make_staff("lab_plat", "Lab technologist", self.facility)
        self.foreign_doctor = self._make_staff("doc_foreign", "Doctor", self.foreign_facility)

        self.patient = Patient.objects.create(
            uhid="P01-0000001",
            tenant=self.tenant,
            registered_facility=self.facility,
            name="Asha Gurung",
            sex=Patient.Sex.FEMALE,
            dob=date(1992, 5, 10),
        )
        self.restricted_patient = Patient.objects.create(
            uhid="P01-0000002",
            tenant=self.tenant,
            registered_facility=self.facility,
            name="Restricted VIP",
            sex=Patient.Sex.MALE,
            dob=date(1985, 3, 20),
            is_restricted=True,
        )
        self.foreign_patient = Patient.objects.create(
            uhid="F01-0000001",
            tenant=self.other_tenant,
            registered_facility=self.foreign_facility,
            name="Foreign Patient",
            sex=Patient.Sex.MALE,
            dob=date(1990, 1, 1),
        )

    def _make_staff(self, username: str, role_name: str, facility: Facility) -> User:
        user = User.objects.create_user(username, f"{username}@test.local", "Pass12345!")
        StaffProfile.objects.create(
            staff_code=f"STF-{username.upper()}",
            full_name=username.replace("_", " ").title(),
            user=user,
            tenant=facility.tenant,
            facility=facility,
            status=StaffProfile.Status.ACTIVE,
        )
        RoleAssignment.objects.create(
            user=user,
            group=Group.objects.get(name=role_name),
            tenant=facility.tenant,
            facility=facility,
            valid_from=date(2026, 1, 1),
        )
        return user

    def client_for(self, user: User, *, tenant_slug="plat-hosp", facility_code="P01"):
        client = APIClient()
        client.force_authenticate(user=user)
        headers = {"HTTP_X_TENANT_SLUG": tenant_slug, "HTTP_X_FACILITY_CODE": facility_code}
        return client, headers

    def open_direct_encounter(self, patient=None, now=None):
        return emr.open_direct_encounter(
            facility=self.facility,
            department=self.dept,
            patient=patient or self.patient,
            encounter_type=Encounter.Type.IPD,
            practitioner=self.doctor,
            now=now or timezone.now(),
        )
