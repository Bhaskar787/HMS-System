from datetime import date, datetime

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.core.models import Department, Facility
from apps.identity.models import RoleAssignment, StaffProfile
from apps.identity.rbac import sync_rbac

from .models import Patient, PatientContact
from .uhid import format_uhid

DIRECTORY_URL = "/api/v1/patients/"


class PatientDirectoryApiTests(APITestCase):
    def setUp(self):
        sync_rbac()
        self.facility = Facility.objects.create(code="A01", name="Main", group_code="A01")
        self.other_facility = Facility.objects.create(code="B02", name="Other", group_code="B02")
        self.department = Department.objects.create(facility=self.facility, code="OPD", name="Outpatient")
        self.front = self.make_user("directory-front", "Front office")
        self.doctor = self.make_user("directory-doctor", "Doctor")
        self.store = self.make_user("directory-store", "Storekeeper / purchase")
        self.client.credentials(HTTP_X_FACILITY_CODE="A01")
        self.client.force_authenticate(self.front)
        self.ram = self.make_patient(1, "Ram Bahadur Thapa", "9800000011")
        self.sita = self.make_patient(2, "Sita Rai", "9800000022", sex=Patient.Sex.FEMALE)
        self.restricted = self.make_patient(3, "Private Record", "9800000033", is_restricted=True)
        self.merged = self.make_patient(4, "Merged Record", "9800000044")
        self.survivor = self.make_patient(5, "Surviving Record", "9800000055")
        Patient.objects.filter(pk=self.merged.pk).update(status=Patient.Status.MERGED, merged_into=self.survivor)
        self.foreign = self.make_patient(1, "Foreign Facility", "9800000099", facility=self.other_facility)
        Patient.objects.filter(pk=self.ram.pk).update(created_at=timezone.make_aware(datetime(2026, 12, 10, 12)))
        Patient.objects.filter(pk=self.sita.pk).update(created_at=timezone.make_aware(datetime(2026, 12, 15, 12)))

    def make_user(self, username, role, *, department=None):
        user = get_user_model().objects.create_user(username=username, password="test-password")
        StaffProfile.objects.create(
            staff_code=f"TEST-{user.pk}", full_name=username, user=user,
            facility=self.facility, department=department,
        )
        RoleAssignment.objects.create(
            user=user, group=Group.objects.get(name=role), facility=self.facility,
            department=department, valid_from=timezone.localdate(),
        )
        return user

    def make_patient(self, n, name, phone, *, facility=None, **extra):
        patient = Patient.objects.create(
            uhid=format_uhid((facility or self.facility).group_code, n),
            registered_facility=facility or self.facility, name=name,
            sex=extra.pop("sex", Patient.Sex.MALE), dob=date(1990, 1, 1), **extra,
        )
        PatientContact.objects.create(
            patient=patient, kind=PatientContact.Kind.MOBILE, value=phone, is_primary=True,
        )
        return patient

    def test_empty_query_lists_only_visible_facility_records_and_is_paginated(self):
        response = self.client.get(DIRECTORY_URL)
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        ids = {row["id"] for row in payload["results"]}
        self.assertEqual(payload["count"], 3)
        self.assertEqual(ids, {str(self.ram.pk), str(self.sita.pk), str(self.survivor.pk)})
        self.assertEqual(payload["page"], 1)
        self.assertEqual(payload["page_size"], 20)

    def test_anonymous_user_is_denied(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(DIRECTORY_URL).status_code, 401)

    def test_role_without_registration_read_is_denied(self):
        self.client.force_authenticate(self.store)
        self.assertEqual(self.client.get(DIRECTORY_URL).status_code, 403)

    def test_department_role_requires_valid_selected_department(self):
        scoped = self.make_user("directory-scoped-doctor", "Doctor", department=self.department)
        self.client.force_authenticate(scoped)
        self.assertEqual(self.client.get(DIRECTORY_URL).status_code, 200)
        self.assertEqual(self.client.get(DIRECTORY_URL, HTTP_X_DEPARTMENT_CODE="INVALID").status_code, 403)
        response = self.client.get(DIRECTORY_URL, HTTP_X_DEPARTMENT_CODE="OPD")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["count"], 3)

    def test_search_matches_name_uhid_and_phone(self):
        for query, expected in (("ram bahadur", self.ram), (self.ram.uhid, self.ram), ("+977 980-0000011", self.ram)):
            response = self.client.get(DIRECTORY_URL, {"search": query})
            self.assertEqual(response.status_code, 200)
            self.assertEqual([row["id"] for row in response.json()["results"]], [str(expected.pk)])

    def test_uhid_filter_is_exact_and_case_insensitive(self):
        response = self.client.get(DIRECTORY_URL, {"uhid": self.ram.uhid.lower()})
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row["id"] for row in response.json()["results"]], [str(self.ram.pk)])
        self.assertEqual(self.client.get(DIRECTORY_URL, {"uhid": "A01-123"}).status_code, 400)
        private = self.client.get(DIRECTORY_URL, {"uhid": self.restricted.uhid})
        self.assertEqual(private.status_code, 200)
        self.assertEqual(private.json()["results"], [])

    def test_phone_join_does_not_duplicate_patient_rows(self):
        PatientContact.objects.create(
            patient=self.ram, kind=PatientContact.Kind.MOBILE, value="9800000011", is_primary=False,
        )
        response = self.client.get(DIRECTORY_URL, {"search": "9800000011"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["count"], 1)
        self.assertEqual(len(response.json()["results"]), 1)

    def test_gender_and_registration_date_filters_can_be_combined(self):
        response = self.client.get(DIRECTORY_URL, {
            "gender": "F", "date_from": "2026-12-11", "date_to": "2026-12-17",
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row["id"] for row in response.json()["results"]], [str(self.sita.pk)])

    def test_invalid_date_range_ordering_and_unknown_parameters_are_rejected(self):
        self.assertEqual(self.client.get(DIRECTORY_URL, {"date_from": "2026-12-18", "date_to": "2026-12-17"}).status_code, 400)
        self.assertEqual(self.client.get(DIRECTORY_URL, {"ordering": "name_normalized"}).status_code, 400)
        self.assertEqual(self.client.get(DIRECTORY_URL, {"clinical_notes": "anything"}).status_code, 400)

    def test_ordering_is_allowlisted_and_stable(self):
        response = self.client.get(DIRECTORY_URL, {"ordering": "name"})
        self.assertEqual([row["name"] for row in response.json()["results"]], ["Ram Bahadur Thapa", "Sita Rai", "Surviving Record"])

    def test_page_size_is_bounded_and_page_navigation_works(self):
        self.assertEqual(self.client.get(DIRECTORY_URL, {"page_size": 101}).status_code, 400)
        first = self.client.get(DIRECTORY_URL, {"page": 1, "page_size": 2}).json()
        second = self.client.get(DIRECTORY_URL, {"page": 2, "page_size": 2}).json()
        self.assertEqual(first["count"], 3)
        self.assertEqual(len(first["results"]), 2)
        self.assertEqual(len(second["results"]), 1)
        self.assertFalse({row["id"] for row in first["results"]} & {row["id"] for row in second["results"]})

    def test_directory_hides_private_data_and_masks_contact(self):
        payload = self.client.get(DIRECTORY_URL, {"uhid": self.ram.uhid}).json()["results"][0]
        self.assertEqual(payload["primary_contact"], "•••• 0011")
        self.assertNotIn("9800000011", str(payload))
        self.assertTrue({"id", "uhid", "name", "name_local", "sex", "dob", "status", "registered_at", "primary_contact"} == set(payload))
        for key in ("identifiers", "consents", "relationships", "medical_history", "clinical_notes"):
            self.assertNotIn(key, payload)

    def test_q_alias_preserves_collection_search_compatibility(self):
        response = self.client.get(DIRECTORY_URL, {"q": self.ram.uhid})
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row["id"] for row in response.json()["results"]], [str(self.ram.pk)])
        self.assertEqual(self.client.get(DIRECTORY_URL, {"q": "Ram", "search": "Sita"}).status_code, 400)
