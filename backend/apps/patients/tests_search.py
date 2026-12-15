"""Tests for the patient search API (GET /api/v1/patients/search/?q=...)."""

from datetime import date

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.core.models import Facility, SecurityAuditEvent
from apps.identity.models import RoleAssignment, StaffProfile
from apps.identity.rbac import sync_rbac

from .models import Patient, PatientContact
from .uhid import format_uhid

URL = "/api/v1/patients/search/"


class PatientSearchApiTests(APITestCase):
    def setUp(self):
        sync_rbac()
        self.facility = Facility.objects.create(code="A01", name="Main", group_code="A01")
        self.front = self.make_user("front", "Front office")          # registration: write
        self.doctor = self.make_user("doctor", "Doctor")              # registration: read
        self.store = self.make_user("store", "Storekeeper / purchase")  # no registration access
        self.client.credentials(HTTP_X_FACILITY_CODE="A01")
        self.client.force_authenticate(self.front)

        self.ram = self.make_patient(1, "Ram Bahadur Thapa", phone="9800000011")
        self.ramesh = self.make_patient(2, "Ramesh Karki", phone="9800000022")
        self.vip = self.make_patient(3, "Ram Prasad Vip", phone="9800000033", is_restricted=True)
        self.old = self.make_patient(4, "Ram Old Record", phone="9800000044")
        self.make_patient(5, "Sita Deceased", status=Patient.Status.DECEASED)
        # "old" was merged into "ram": a retired record must never be offered.
        Patient.objects.filter(pk=self.old.pk).update(status=Patient.Status.MERGED, merged_into=self.ram)

    def make_user(self, username, role):
        user = get_user_model().objects.create_user(username=username, password="x")
        StaffProfile.objects.create(staff_code=username.upper(), full_name=username, user=user, facility=self.facility)
        RoleAssignment.objects.create(
            user=user, group=Group.objects.get(name=role), facility=self.facility, valid_from=timezone.localdate(),
        )
        return user

    def make_patient(self, n, name, phone=None, **extra):
        patient = Patient.objects.create(
            uhid=format_uhid("A01", n), registered_facility=self.facility,
            name=name, sex="M", dob=date(1990, 1, 1), **extra,
        )
        if phone:
            PatientContact.objects.create(patient=patient, kind="mobile", value=phone, is_primary=True)
        return patient

    def search(self, q):
        return self.client.get(URL, {"q": q})

    def names(self, response):
        return sorted(p["name"] for p in response.json())

    # --- finding patients ---

    def test_by_uhid(self):
        response = self.search(self.ram.uhid)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()[0]["id"], str(self.ram.id))     # the UUID booking needs

    def test_by_uhid_lower_case(self):
        self.assertEqual(self.names(self.search(self.ram.uhid.lower())), ["Ram Bahadur Thapa"])

    def test_by_phone_in_any_format(self):
        for typed in ("9800000011", "+977 980-0000011", "९८००००००११"):
            self.assertEqual(self.names(self.search(typed)), ["Ram Bahadur Thapa"], typed)

    def test_by_part_of_name_ignores_case(self):
        self.assertEqual(self.names(self.search("RAM")), ["Ram Bahadur Thapa", "Ramesh Karki"])

    def test_name_needs_three_letters(self):
        self.assertEqual(self.search("ra").json(), [])

    def test_result_fields(self):
        result = self.search(self.ram.uhid).json()[0]
        self.assertEqual(set(result), {"id", "uhid", "name", "name_local", "sex", "dob", "status"})

    # --- privacy and safety rules ---

    def test_merged_record_never_returned(self):
        self.assertNotIn("Ram Old Record", self.names(self.search("ram")))
        self.assertEqual(self.search(self.old.uhid).json(), [])
        self.assertEqual(self.search("9800000044").json(), [])

    def test_restricted_hidden_from_name_and_phone(self):
        self.assertNotIn("Ram Prasad Vip", self.names(self.search("ram")))
        self.assertEqual(self.search("9800000033").json(), [])

    def test_restricted_found_by_exact_uhid(self):
        self.assertEqual(self.names(self.search(self.vip.uhid)), ["Ram Prasad Vip"])

    def test_deceased_shown_with_status(self):
        result = self.search("sita").json()
        self.assertEqual(result[0]["status"], "deceased")

    # --- permissions and audit ---

    def test_read_only_role_can_search(self):
        self.client.force_authenticate(self.doctor)
        self.assertEqual(self.search("ram").status_code, 200)

    def test_role_without_registration_access_is_refused(self):
        self.client.force_authenticate(self.store)
        self.assertEqual(self.search("ram").status_code, 403)

    def test_missing_q_is_400(self):
        self.assertEqual(self.client.get(URL).status_code, 400)

    def test_search_is_audited_without_the_search_text(self):
        self.search("ram bahadur")
        event = SecurityAuditEvent.objects.filter(action="patient.searched").latest("id")
        self.assertEqual(event.metadata, {"by": "name", "results": 1})
        self.assertNotIn("ram", str(event.metadata).lower())