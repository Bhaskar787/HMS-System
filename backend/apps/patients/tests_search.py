"""Tests for the patient search API (GET /api/v1/patients/search/?q=...)."""

from datetime import date

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.core.models import Facility, SecurityAuditEvent
from apps.identity.models import ModulePermission, RoleAssignment, RolePermission, StaffProfile
from apps.identity.rbac import sync_rbac

from .models import Patient, PatientContact
from .uhid import format_uhid

URL = "/api/v1/patients/search/"


class PatientSearchApiTests(APITestCase):
    def setUp(self):
        sync_rbac()
        self.facility = Facility.objects.create(code="A01", name="Main", group_code="A01")
        self.other_facility = Facility.objects.create(code="B02", name="Other", group_code="B02")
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
        return sorted(p["name"] for p in response.json()["results"])

    # --- finding patients ---

    def test_by_uhid(self):
        response = self.search(self.ram.uhid)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["results"][0]["id"], str(self.ram.id))     # the UUID booking needs

    def test_by_uhid_lower_case(self):
        self.assertEqual(self.names(self.search(self.ram.uhid.lower())), ["Ram Bahadur Thapa"])

    def test_by_phone_in_any_format(self):
        for typed in ("9800000011", "+977 980-0000011", "९८००००००११"):
            self.assertEqual(self.names(self.search(typed)), ["Ram Bahadur Thapa"], typed)

    def test_by_part_of_name_ignores_case(self):
        self.assertEqual(self.names(self.search("RAM")), ["Ram Bahadur Thapa", "Ramesh Karki"])

    def test_name_needs_three_letters(self):
        self.assertEqual(self.search("ra").json()["results"], [])

    def test_result_fields(self):
        result = self.search(self.ram.uhid).json()["results"][0]
        self.assertEqual(set(result), {"id", "uhid", "name", "name_local", "sex", "dob", "status"})

    # --- privacy and safety rules ---

    def test_merged_record_never_returned(self):
        self.assertNotIn("Ram Old Record", self.names(self.search("ram")))
        self.assertEqual(self.search(self.old.uhid).json()["results"], [])
        self.assertEqual(self.search("9800000044").json()["results"], [])

    def test_restricted_hidden_from_name_and_phone(self):
        self.assertNotIn("Ram Prasad Vip", self.names(self.search("ram")))
        self.assertEqual(self.search("9800000033").json()["results"], [])

    def test_restricted_hidden_from_exact_uhid(self):
        self.assertEqual(self.search(self.vip.uhid).json()["results"], [])

    def test_deceased_shown_with_status(self):
        result = self.search("sita").json()
        self.assertEqual(result["results"][0]["status"], "deceased")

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
        self.assertEqual(event.metadata, {"by": "name", "results": 1, "page": 1})
        self.assertNotIn("ram", str(event.metadata).lower())

    def test_exact_uhid_and_other_searches_are_facility_scoped(self):
        foreign = Patient.objects.create(
            uhid=format_uhid("B02", 1), registered_facility=self.other_facility,
            name="Ram Foreign Patient", sex="M", dob=date(1990, 1, 1),
        )
        PatientContact.objects.create(patient=foreign, kind="mobile", value="9800000099", is_primary=True)
        for query in (foreign.uhid, "Ram Foreign Patient", "9800000099"):
            self.assertEqual(self.search(query).json()["results"], [], query)

    def test_search_paginates_with_stable_order_and_total(self):
        for number in range(20, 45):
            self.make_patient(number, f"Patient Number {number:02}")
        first = self.client.get(URL, {"q": "patient number", "page": 1, "page_size": 10}).json()
        second = self.client.get(URL, {"q": "patient number", "page": 2, "page_size": 10}).json()
        self.assertEqual(first["count"], 25)
        self.assertEqual(first["page_size"], 10)
        self.assertEqual(len(first["results"]), 10)
        self.assertEqual(len(second["results"]), 10)
        self.assertTrue(first["next"])
        self.assertFalse({row["id"] for row in first["results"]} & {row["id"] for row in second["results"]})

    def test_page_size_above_limit_is_rejected(self):
        self.assertEqual(self.client.get(URL, {"q": "ram", "page_size": 101}).status_code, 400)

    def test_patient_detail_update_and_immutable_uhid(self):
        url = f"/api/v1/patients/{self.ram.pk}/"
        detail = self.client.get(url)
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["uhid"], self.ram.uhid)
        cache.clear()
        body = {"changes": {"name_local": "राम"}, "reason": "Documented correction"}
        self.assertEqual(self.client.patch(url, body, format="json").status_code, 403)
        RolePermission.objects.get_or_create(group=Group.objects.get(name="Front office"),
            permission=ModulePermission.objects.get(code="registration.correct_patient"))
        preview = self.client.post(url + "correction-preview/", body, format="json")
        self.assertEqual(preview.status_code, 200)
        updated = self.client.patch(url, {**body, "confirmation": preview.data["confirmation"], "password": "x"}, format="json")
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json()["name_local"], "राम")
        self.assertEqual(self.client.patch(url, {"uhid": "A01-0000002-9"}, format="json").status_code, 400)
        self.assertEqual(SecurityAuditEvent.objects.filter(action="patient.viewed").count(), 1)
        self.assertEqual(SecurityAuditEvent.objects.filter(action="patient.demographics.corrected").count(), 1)

    def test_patient_detail_hides_foreign_restricted_and_merged_records(self):
        foreign = Patient.objects.create(
            uhid=format_uhid("B02", 2), registered_facility=self.other_facility,
            name="Foreign Patient", sex="M", dob=date(1990, 1, 1),
        )
        for patient in (foreign, self.vip, self.old):
            self.assertEqual(self.client.get(f"/api/v1/patients/{patient.pk}/").status_code, 404)

    def test_patient_update_requires_write_permission(self):
        self.client.force_authenticate(self.doctor)
        response = self.client.patch(f"/api/v1/patients/{self.ram.pk}/", {"name": "Blocked"}, format="json")
        self.assertEqual(response.status_code, 403)
