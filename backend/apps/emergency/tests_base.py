"""Synthetic hospital shared by the emergency tests."""
from datetime import date

from django.contrib.auth.models import Group
from rest_framework.test import APIClient

from apps.core.models import Department
from apps.core.modules import set_module_enabled
from apps.core.tenants import onboard_tenant
from apps.emergency import services
from apps.emergency.models import EmergencyBed
from apps.identity.models import PractitionerProfile, RoleAssignment, StaffProfile, User
from apps.identity.rbac import sync_rbac
from apps.patients.models import Patient
from apps.patients.services import register_patient

PASSWORD = "Synthetic-pass-1"
API = "/api/v1/emergency/"
NO_TARGETS = {f"target_minutes_{level}": None for level in range(1, 6)}


class EmergencyBase:
    """Mix into TestCase or TransactionTestCase."""

    def setUp(self):
        sync_rbac()
        self.tenant, self.facility = onboard_tenant(
            slug="er-a", name="ER A", plan_code="growth", facility_code="E01", facility_name="ER A")
        set_module_enabled(self.facility, "emergency", True)
        self.er = Department.objects.create(facility=self.facility, code="ER", name="Emergency")
        self.ward = Department.objects.create(facility=self.facility, code="MED", name="Medicine")
        self.admin = self.staff("admin", "Hospital administrator")
        self.nurse = self.staff("nurse", "Nurse")
        self.doctor = self.staff("doctor", "Doctor")
        self.other_doctor = self.staff("doctor2", "Doctor")
        self.desk = self.staff("desk", "Front office")
        self.cashier = self.staff("cashier", "Cashier / billing")
        services.save_settings(facility=self.facility, department=self.er, targets=NO_TARGETS, user=self.admin)
        self.bed1, self.bed2 = (
            EmergencyBed.objects.create(facility=self.facility, code=code) for code in ("B1", "B2"))

    def staff(self, username, role, facility=None, department=None):
        facility = facility or self.facility
        user = User.objects.create_user(f"{facility.code}-{username}", password=PASSWORD)
        profile = StaffProfile.objects.create(
            staff_code=f"{facility.code}-{username}", full_name=f"Synthetic {username}", user=user, facility=facility)
        RoleAssignment.objects.create(
            user=user, group=Group.objects.get(name=role), facility=facility, department=department,
            valid_from=date(2026, 1, 1))
        if role == "Doctor":
            PractitionerProfile.objects.create(staff=profile, registration_no=f"SYN-{facility.code}-{username}")
        return user

    def patient(self, name="Test Example Rai", facility=None) -> Patient:
        return register_patient(
            facility=facility or self.facility, registered_by=None,
            data={"name": name, "sex": "F", "dob": date(1990, 1, 1)})

    def visit(self, patient=None, **changes):
        return services.register_visit(**{
            "facility": self.facility, "patient": patient or self.patient(), "complaint": "Chest pain",
            "user": self.nurse, **changes})

    def client_for(self, user, facility=None, **headers):
        client = APIClient()
        client.force_authenticate(user)
        client.credentials(HTTP_X_FACILITY_CODE=(facility or self.facility).code, **headers)
        return client

    def call(self, user, method, path, body=None, expect=200, **kwargs):
        response = getattr(self.client_for(user, **kwargs), method)(API + path, body, format="json")
        self.assertEqual(response.status_code, expect, getattr(response, "data", response))
        return response.data
