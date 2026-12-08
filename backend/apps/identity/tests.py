from datetime import date

from django.contrib.auth.models import Group
from django.db import IntegrityError, transaction
from django.test import TestCase
from rest_framework.test import APITestCase

from apps.core.models import Facility

from .models import PractitionerProfile, RoleAssignment, StaffProfile, User


class AuthTests(APITestCase):
    def setUp(self):
        User.objects.create_user(username="doc", password="TestPass#2026")

    def test_me_requires_token(self):
        response = self.client.get("/api/v1/auth/me/")
        self.assertEqual(response.status_code, 401)

    def test_login_and_me(self):
        response = self.client.post(
            "/api/v1/auth/login/",
            {"username": "doc", "password": "TestPass#2026"},
        )
        self.assertEqual(response.status_code, 200)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")
        me = self.client.get("/api/v1/auth/me/")
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.data["username"], "doc")
        self.assertFalse(me.data["is_superuser"])

    def test_wrong_password(self):
        response = self.client.post(
            "/api/v1/auth/login/",
            {"username": "doc", "password": "wrong"},
        )
        self.assertEqual(response.status_code, 401)


class StaffModelTests(TestCase):
    def setUp(self):
        self.facility = Facility.objects.create(code="A01", name="Main", group_code="A01")

    def test_staff_without_login(self):
        staff = StaffProfile.objects.create(staff_code="S001", full_name="Sita Rai", facility=self.facility)
        self.assertIsNone(staff.user)
        self.assertEqual(staff.status, "active")

    def test_staff_code_unique(self):
        StaffProfile.objects.create(staff_code="S001", full_name="A", facility=self.facility)
        with self.assertRaises(IntegrityError), transaction.atomic():
            StaffProfile.objects.create(staff_code="S001", full_name="B", facility=self.facility)

    def test_left_before_joined_rejected(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            StaffProfile.objects.create(
                staff_code="S002", full_name="C", facility=self.facility,
                joined_on=date(2026, 1, 10), left_on=date(2026, 1, 1),
            )

    def test_registration_number_unique_per_council(self):
        a = StaffProfile.objects.create(staff_code="D1", full_name="Dr A", facility=self.facility)
        b = StaffProfile.objects.create(staff_code="D2", full_name="Dr B", facility=self.facility)
        PractitionerProfile.objects.create(staff=a, council="NMC", registration_no="1234")
        with self.assertRaises(IntegrityError), transaction.atomic():
            PractitionerProfile.objects.create(staff=b, council="NMC", registration_no="1234")
        PractitionerProfile.objects.create(staff=b, council="NNC", registration_no="1234")

    def test_role_assignment_dates(self):
        user = User.objects.create_user(username="u1", password="x")
        group = Group.objects.create(name="Doctor")
        with self.assertRaises(IntegrityError), transaction.atomic():
            RoleAssignment.objects.create(
                user=user, group=group, facility=self.facility,
                valid_from=date(2026, 2, 1), valid_to=date(2026, 1, 1),
            )
