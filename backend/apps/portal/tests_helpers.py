"""Synthetic fixtures and SMS capture for automated tests only."""
from django.contrib.auth import get_user_model
from django.utils import timezone
import uuid

from apps.core.models import Facility
from apps.patients.services import register_patient
from .models import PatientAccount

OTP_TEST_KEY = "test-only-key-for-otp-verification-32-characters"


class CapturedSMS:
    def __init__(self):
        self.messages = []

    def send_code(self, mobile, code):
        self.messages.append((mobile, code))

    @property
    def code(self):
        return self.messages[-1][1]


def make_verified_account(*, name, sex, dob, phone):
    from apps.core.modules import set_module_enabled
    facility = Facility.objects.get(code="A01")
    set_module_enabled(facility, "portal", True)
    patient = register_patient(facility=facility, registered_by=None, data={
        "name": name, "sex": sex, "dob": dob,
        "contacts": [{"kind": "mobile", "value": phone, "is_primary": True, "is_verified": True}],
    })
    user = get_user_model().objects.create_user(username=f"patient-{uuid.uuid4().hex}")
    return PatientAccount.objects.create(user=user, patient=patient, phone=phone,
        is_verified=True, phone_verified_at=timezone.now(), consent_at=timezone.now())
