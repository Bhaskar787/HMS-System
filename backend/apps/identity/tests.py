from datetime import date, timedelta
from unittest.mock import patch

from django.contrib.auth.models import Group
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone
from rest_framework.request import Request
from rest_framework.test import APIRequestFactory, APITestCase
from rest_framework_simplejwt.tokens import RefreshToken

from apps.core.audit_context import get_current_user_id, set_current_user_id
from apps.core.models import Department, Facility, SecurityAuditEvent

from .authentication import AuditJWTAuthentication
from .models import PractitionerProfile, RoleAssignment, StaffProfile, User
from .selectors import registrations_expiring
from .services import mark_staff_left
from .throttling import LoginIPThrottle, LoginUserThrottle


class AuthTests(APITestCase):
    def setUp(self):
        cache.clear()  # login throttle counters live in the cache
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
        event = SecurityAuditEvent.objects.get(action="auth.login.succeeded")
        self.assertEqual(event.actor, User.objects.get(username="doc"))
        self.assertEqual(event.result, SecurityAuditEvent.Result.SUCCESS)

    def test_wrong_password(self):
        response = self.client.post(
            "/api/v1/auth/login/",
            {"username": "doc", "password": "wrong"},
        )
        self.assertEqual(response.status_code, 401)
        event = SecurityAuditEvent.objects.get(action="auth.login.failed")
        self.assertEqual(event.metadata["username"], "doc")
        self.assertNotIn("password", event.metadata)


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


class MeEndpointTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.facility = Facility.objects.create(code="A01", name="Main", group_code="A01")
        self.user = User.objects.create_user(username="doc", password="TestPass#2026")
        self.client.force_authenticate(self.user)

    def test_plain_user_has_no_staff_or_roles(self):
        data = self.client.get("/api/v1/auth/me/").data
        self.assertIsNone(data["staff"])
        self.assertEqual(data["roles"], [])
        self.assertFalse(data["must_change_password"])

    def test_returns_staff_record_and_only_todays_roles(self):
        dept = Department.objects.create(facility=self.facility, code="MED", name="Medicine")
        StaffProfile.objects.create(
            staff_code="S001", full_name="Dr Sita Rai", designation="Consultant",
            user=self.user, facility=self.facility, department=dept,
        )
        doctor = Group.objects.create(name="Doctor")
        old = Group.objects.create(name="Old role")
        today = timezone.localdate()
        RoleAssignment.objects.create(user=self.user, group=doctor, facility=self.facility,
                                      department=dept, valid_from=today - timedelta(days=5))
        RoleAssignment.objects.create(user=self.user, group=old, facility=self.facility,
                                      valid_from=today - timedelta(days=30), valid_to=today - timedelta(days=1))
        RoleAssignment.objects.create(user=self.user, group=old, facility=self.facility,
                                      valid_from=today + timedelta(days=10))
        data = self.client.get("/api/v1/auth/me/").data
        self.assertEqual(data["staff"]["staff_code"], "S001")
        self.assertEqual(data["staff"]["facility"], "A01")
        self.assertEqual(data["staff"]["department"], "MED")
        self.assertEqual([r["role"] for r in data["roles"]], ["Doctor"])
        self.assertEqual(data["roles"][0]["department"], "MED")


class LoginThrottleTests(APITestCase):
    def setUp(self):
        cache.clear()
        User.objects.create_user(username="doc", password="TestPass#2026")
        User.objects.create_user(username="nurse", password="TestPass#2026")

    def attempt(self, username, password="wrong"):
        return self.client.post("/api/v1/auth/login/", {"username": username, "password": password})

    def test_repeated_guesses_on_one_account_are_blocked(self):
        with patch.object(LoginUserThrottle, "THROTTLE_RATES", {"login": "3/min"}):
            codes = [self.attempt("doc").status_code for _ in range(5)]
            self.assertEqual(codes, [401, 401, 401, 429, 429])
            # another account from the same IP is not locked out by this
            self.assertEqual(self.attempt("nurse").status_code, 401)

    def test_one_ip_trying_many_usernames_is_blocked(self):
        with patch.object(LoginIPThrottle, "THROTTLE_RATES", {"login_ip": "3/min"}):
            codes = [self.attempt(f"user{i}").status_code for i in range(5)]
            self.assertEqual(codes, [401, 401, 401, 429, 429])


class AuditJwtTests(TestCase):
    def tearDown(self):
        set_current_user_id(None)  # never leave an acting user behind in the test thread

    def test_authentication_tells_the_audit_layer_who_is_acting(self):
        user = User.objects.create_user(username="doc", password="x")
        token = RefreshToken.for_user(user).access_token
        request = Request(APIRequestFactory().get("/", HTTP_AUTHORIZATION=f"Bearer {token}"))
        result = AuditJWTAuthentication().authenticate(request)
        self.assertEqual(result[0], user)
        self.assertEqual(get_current_user_id(), user.id)

    def test_unauthenticated_request_sets_nobody(self):
        request = Request(APIRequestFactory().get("/"))
        self.assertIsNone(AuditJWTAuthentication().authenticate(request))
        self.assertIsNone(get_current_user_id())


class RoleAssignmentUniquenessTests(TestCase):
    def setUp(self):
        self.facility = Facility.objects.create(code="A01", name="Main", group_code="A01")
        self.dept = Department.objects.create(facility=self.facility, code="MED", name="Medicine")
        self.user = User.objects.create_user(username="u1", password="x")
        self.group = Group.objects.create(name="Doctor")

    def assign(self, department=None, valid_from=date(2026, 1, 1)):
        return RoleAssignment.objects.create(
            user=self.user, group=self.group, facility=self.facility,
            department=department, valid_from=valid_from,
        )

    def test_duplicate_with_department_rejected(self):
        self.assign(self.dept)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.assign(self.dept)

    def test_duplicate_facility_wide_rejected(self):
        self.assign(None)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.assign(None)

    def test_different_start_date_or_department_is_fine(self):
        self.assign(None)
        self.assign(None, valid_from=date(2026, 6, 1))
        self.assign(self.dept)


class StaffLeaverTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.facility = Facility.objects.create(code="A01", name="Main", group_code="A01")
        self.user = User.objects.create_user(username="doc", password="TestPass#2026")
        self.staff = StaffProfile.objects.create(
            staff_code="S001", full_name="Dr A", user=self.user, facility=self.facility,
            joined_on=date(2025, 1, 1),
        )
        group = Group.objects.create(name="Doctor")
        self.role = RoleAssignment.objects.create(
            user=self.user, group=group, facility=self.facility, valid_from=date(2025, 1, 1)
        )

    def test_leaver_is_disabled_everywhere(self):
        login = self.client.post("/api/v1/auth/login/", {"username": "doc", "password": "TestPass#2026"})
        access, refresh = login.data["access"], login.data["refresh"]

        mark_staff_left(self.staff, left_on=date(2026, 12, 1))

        self.staff.refresh_from_db()
        self.user.refresh_from_db()
        self.role.refresh_from_db()
        self.assertEqual(self.staff.status, "left")
        self.assertEqual(self.staff.left_on, date(2026, 12, 1))
        self.assertFalse(self.user.is_active)
        self.assertEqual(self.role.valid_to, date(2026, 12, 1))

        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
        self.assertEqual(self.client.get("/api/v1/auth/me/").status_code, 401)
        self.client.credentials()
        self.assertEqual(self.client.post("/api/v1/auth/refresh/", {"refresh": refresh}).status_code, 401)
        self.assertEqual(
            self.client.post("/api/v1/auth/login/", {"username": "doc", "password": "TestPass#2026"}).status_code, 401
        )

    def test_staff_without_login_can_leave(self):
        staff = StaffProfile.objects.create(staff_code="S002", full_name="B", facility=self.facility)
        mark_staff_left(staff)
        staff.refresh_from_db()
        self.assertEqual(staff.status, "left")

    def test_future_dated_role_keeps_valid_to_not_before_valid_from(self):
        group = Group.objects.create(name="Nurse")
        future = RoleAssignment.objects.create(
            user=self.user, group=group, facility=self.facility, valid_from=date(2027, 1, 1)
        )
        mark_staff_left(self.staff, left_on=date(2026, 12, 1))
        future.refresh_from_db()
        self.assertEqual(future.valid_to, date(2027, 1, 1))


class RegistrationExpirySelectorTests(TestCase):
    def test_lists_expired_and_soon_to_expire_active_practitioners(self):
        facility = Facility.objects.create(code="A01", name="Main", group_code="A01")
        today = timezone.localdate()

        def doctor(code, valid_until, status="active"):
            staff = StaffProfile.objects.create(staff_code=code, full_name=code, facility=facility, status=status)
            PractitionerProfile.objects.create(staff=staff, council="NMC", registration_no=code, valid_until=valid_until)

        doctor("EXPIRED", today - timedelta(days=3))
        doctor("SOON", today + timedelta(days=30))
        doctor("LATER", today + timedelta(days=400))
        doctor("NODATE", None)
        doctor("LEFT", today - timedelta(days=3), status="left")
        codes = [p.staff.staff_code for p in registrations_expiring(within_days=60)]
        self.assertEqual(codes, ["EXPIRED", "SOON"])
