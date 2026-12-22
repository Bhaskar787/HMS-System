from datetime import date, timedelta
from unittest.mock import patch

from django.contrib.auth.models import Group
from django.core.cache import cache
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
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
        Facility.objects.create(code="A01", name="Main", group_code="A01")
        user = User.objects.create_user(username="doc", password="TestPass#2026")
        StaffProfile.objects.create(staff_code="DOC-1", full_name="Doctor", user=user, facility=Facility.objects.get(code="A01"))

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
        self.assertNotIn("username", event.metadata)
        self.assertNotIn("password", event.metadata)

    def test_django_superuser_can_use_hms_login_without_staff_profile(self):
        admin = User.objects.create_superuser(username="root", email="root@example.test", password="AdminPass#2026")
        response = self.client.post("/api/v1/auth/login/", {"username": "root", "password": "AdminPass#2026"})
        self.assertEqual(response.status_code, 200)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}", HTTP_X_FACILITY_CODE="A01")
        profile = self.client.get("/api/v1/auth/me/")
        self.assertEqual(profile.status_code, 200)
        self.assertEqual(profile.data["id"], admin.id)
        self.assertTrue(profile.data["is_superuser"])
        self.assertIsNone(profile.data["staff"])
        self.assertEqual(profile.data["facility"], "A01")

    def test_inactive_user_cannot_log_in(self):
        user = User.objects.get(username="doc")
        user.is_active = False
        user.save(update_fields=["is_active"])
        response = self.client.post("/api/v1/auth/login/", {"username": "doc", "password": "TestPass#2026"})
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


@override_settings(STAFF_RESEND_COOLDOWN_SECONDS=0)
class OnboardingApiTests(APITestCase):
    def setUp(self):
        cache.clear()
        call_command("seed_initial")
        from .rbac import sync_rbac
        sync_rbac()
        self.facility = Facility.objects.get(code="A01")
        self.superuser = User.objects.create_superuser("root", "root@example.test", "AdminPass#2026")
        self.client.force_authenticate(self.superuser)
        self.client.defaults["HTTP_X_FACILITY_CODE"] = "A01"
        from .sessions import issue_password_credential
        self.issued_credentials = {}
        self.setup_authorizations = {}
        def capture_credential(user, purpose):
            token = issue_password_credential(user, purpose)
            self.issued_credentials[user.username] = (purpose, token)
            return token
        self.credential_patch = patch("apps.identity.onboarding_views.issue_password_credential", side_effect=capture_credential)
        self.credential_patch.start()
        self.addCleanup(self.credential_patch.stop)

    def setup_token(self, username):
        purpose, token = self.issued_credentials[username]
        if purpose == "reset":
            return token
        if username not in self.setup_authorizations:
            from rest_framework.test import APIClient
            client = APIClient()
            result = client.post("/api/v1/auth/login/", {"username": username, "password": token}, format="json")
            self.assertEqual(result.status_code, 200, result.data)
            self.setup_authorizations[username] = result.data["setup_authorization"]
        return self.setup_authorizations[username]

    def test_superuser_can_access_hms_administration_without_role_assignment(self):
        response = self.client.get("/api/v1/roles/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Doctor", [row["name"] for row in response.data])

    def test_superuser_creates_facility_and_module_flags(self):
        response = self.client.post("/api/v1/facilities/", {
            "code": "B02", "name": "Branch", "group_code": "A01",
        })
        self.assertEqual(response.status_code, 201)
        self.assertTrue(response.data["is_active"])
        from apps.core.models import FacilityModule
        self.assertGreater(FacilityModule.objects.filter(facility__code="B02").count(), 0)

    def test_facility_admin_can_create_staff_and_staff_uses_same_login(self):
        dept = Department.objects.create(facility=self.facility, code="MED", name="Medicine")
        account_payload = {
            "staff_code": "D100", "username": "doctor1", "email": "doctor1@example.test", "email_confirmed": True,
            "full_name": "Dr Example", "designation": "Doctor", "department": dept.code,
            "role": "Doctor",
        }
        response = self.client.post("/api/v1/staff/accounts/", account_payload)
        self.assertEqual(response.status_code, 201, response.data)
        self.assertNotIn("setup_token", response.data)
        self.assertNotIn("password", response.data)
        user = User.objects.get(username="doctor1")
        self.assertFalse(user.is_superuser)
        self.assertFalse(user.is_staff)
        self.assertTrue(user.must_change_password)
        self.assertEqual(RoleAssignment.objects.get(user=user).facility, self.facility)
        listed = self.client.get("/api/v1/staff/accounts/")
        listed_doctor = next(row for row in listed.data if row["staff_code"] == "D100")
        self.assertEqual(listed_doctor["username"], "doctor1")
        self.assertEqual(listed_doctor["email"], "doctor1@example.test")
        self.assertEqual(listed_doctor["roles"][0]["name"], "Doctor")
        self.assertEqual(listed_doctor["roles"][0]["status"], "active")
        duplicate = self.client.post("/api/v1/staff/accounts/", account_payload)
        self.assertEqual(duplicate.status_code, 400)
        self.assertEqual(User.objects.filter(username="doctor1").count(), 1)
        token_response = self.client.post("/api/v1/auth/password/setup/", {
            "token": self.setup_token("doctor1"), "password": "DoctorPass#2026",
        })
        self.assertEqual(token_response.status_code, 204, token_response.data)
        replay = self.client.post("/api/v1/auth/password/setup/", {
            "token": self.setup_token("doctor1"), "password": "AnotherPass#2026",
        })
        self.assertEqual(replay.status_code, 401)
        user.refresh_from_db()
        self.assertFalse(user.must_change_password)
        self.client.force_authenticate(None)
        login = self.client.post("/api/v1/auth/login/", {"username": "doctor1", "password": "DoctorPass#2026"})
        self.assertEqual(login.status_code, 200)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {login.data['access']}", HTTP_X_FACILITY_CODE="A01")
        me = self.client.get("/api/v1/auth/me/")
        self.assertEqual(me.data["facility"], "A01")
        self.assertEqual([role["role"] for role in me.data["roles"]], ["Doctor"])
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {login.data['access']}", HTTP_X_FACILITY_CODE="B02")
        self.assertEqual(self.client.get("/api/v1/staff/accounts/").status_code, 403)

    def test_admin_can_resend_setup_link_only_while_staff_password_is_pending(self):
        response = self.client.post("/api/v1/staff/accounts/", {
            "staff_code": "N101", "username": "nurse-resend", "email": "nurse-resend@example.test", "email_confirmed": True,
            "full_name": "Nurse Resend", "role": "Nurse",
        })
        self.assertEqual(response.status_code, 201, response.data)
        first = self.issued_credentials["nurse-resend"][1]
        resent = self.client.post("/api/v1/staff/accounts/N101/setup-link/", {"email_confirmed": True}, format="json")
        self.assertEqual(resent.status_code, 200, resent.data)
        self.assertEqual(resent.data["staff_code"], "N101")
        self.assertEqual(resent.data["username"], "nurse-resend")
        self.assertEqual(resent.data["delivery_status"], "pending")
        self.assertNotEqual(first, self.issued_credentials["nurse-resend"][1])

        listing = self.client.get("/api/v1/staff/accounts/")
        self.assertTrue(next(row for row in listing.data if row["staff_code"] == "N101")["must_change_password"])
        setup = self.client.post("/api/v1/auth/password/setup/", {
            "token": self.setup_token("nurse-resend"), "password": "NursePass#2026",
        })
        self.assertEqual(setup.status_code, 204)
        self.assertEqual(self.client.post("/api/v1/staff/accounts/N101/setup-link/", {"email_confirmed": True}, format="json").status_code, 400)
        listing = self.client.get("/api/v1/staff/accounts/")
        self.assertFalse(next(row for row in listing.data if row["staff_code"] == "N101")["must_change_password"])

    def test_staff_setup_link_resend_is_facility_scoped(self):
        response = self.client.post("/api/v1/staff/accounts/", {
            "staff_code": "N102", "username": "nurse-scope", "email": "nurse-scope@example.test", "email_confirmed": True,
            "full_name": "Nurse Scope", "role": "Nurse",
        })
        self.assertEqual(response.status_code, 201)
        Facility.objects.create(code="B02", name="Branch", group_code="A01")
        self.client.defaults["HTTP_X_FACILITY_CODE"] = "B02"
        self.assertEqual(self.client.post("/api/v1/staff/accounts/N102/setup-link/").status_code, 404)

    def test_admin_can_create_password_reset_link_for_ready_staff_account(self):
        created = self.client.post("/api/v1/staff/accounts/", {
            "staff_code": "N103", "username": "nurse-reset", "email": "nurse-reset@example.test", "email_confirmed": True,
            "full_name": "Nurse Reset", "role": "Nurse",
        })
        self.assertEqual(created.status_code, 201, created.data)
        first_setup = self.client.post("/api/v1/auth/password/setup/", {
            "token": self.setup_token("nurse-reset"), "password": "Initial#Password936",
        })
        self.assertEqual(first_setup.status_code, 204)

        reset = self.client.post("/api/v1/staff/accounts/N103/password-reset-link/", {"email_confirmed": True, "identity_verified": True}, format="json")
        self.assertEqual(reset.status_code, 200, reset.data)
        listing = self.client.get("/api/v1/staff/accounts/")
        row = next(item for item in listing.data if item["staff_code"] == "N103")
        self.assertTrue(row["must_change_password"])

        completed = self.client.post("/api/v1/auth/password/setup/", {
            "token": self.setup_token("nurse-reset"), "password": "Fresh#Password936",
        })
        self.assertEqual(completed.status_code, 204, completed.data)
        self.client.force_authenticate(None)
        self.assertEqual(self.client.post("/api/v1/auth/login/", {
            "username": "nurse-reset", "password": "Initial#Password936",
        }).status_code, 401)
        new_login = self.client.post("/api/v1/auth/login/", {
            "username": "nurse-reset", "password": "Fresh#Password936",
        })
        self.assertEqual(new_login.status_code, 200, new_login.data)

    def test_staff_password_setup_succeeds_without_authenticated_request_user(self):
        created = self.client.post("/api/v1/staff/accounts/", {
            "staff_code": "N104", "username": "nurse-anon-setup", "email": "nurse-anon@example.test", "email_confirmed": True,
            "full_name": "Nurse Anonymous Setup", "role": "Nurse",
        })
        self.assertEqual(created.status_code, 201, created.data)
        self.client.force_authenticate(None)
        completed = self.client.post("/api/v1/auth/password/setup/", {
            "token": self.setup_token("nurse-anon-setup"), "password": "Valid#Password936",
        })
        self.assertEqual(completed.status_code, 204, completed.data)
        event = SecurityAuditEvent.objects.get(action="auth.password.setup", resource_id=str(User.objects.get(username="nurse-anon-setup").pk))
        self.assertEqual(event.facility, self.facility)

    def test_hospital_admin_can_create_staff_but_cannot_elevate_privileges(self):
        admin = User.objects.create_user("hospital-admin", password="AdminPass#2026")
        StaffProfile.objects.create(staff_code="HA-01", full_name="Hospital Admin", user=admin, facility=self.facility)
        RoleAssignment.objects.create(user=admin, group=Group.objects.get(name="Hospital administrator"),
                                      facility=self.facility, valid_from=timezone.localdate())
        self.client.force_authenticate(admin)
        response = self.client.post("/api/v1/staff/accounts/", {
            "staff_code": "N100", "username": "nurse1", "email": "nurse1@example.test", "email_confirmed": True,
            "full_name": "Nurse Example", "role": "Nurse", "is_superuser": True,
        })
        self.assertEqual(response.status_code, 201, response.data)
        created = User.objects.get(username="nurse1")
        self.assertFalse(created.is_superuser)
        self.assertFalse(created.is_staff)
        setup = self.client.post("/api/v1/auth/password/setup/", {
            "token": self.setup_token("nurse1"), "password": "NursePass#2026",
        })
        self.assertEqual(setup.status_code, 204)
        disabled = self.client.patch("/api/v1/staff/accounts/N100/status/", {"is_active": False})
        self.assertEqual(disabled.status_code, 200)
        self.assertFalse(disabled.data["is_active"])
        self.client.force_authenticate(None)
        login = self.client.post("/api/v1/auth/login/", {"username": "nurse1", "password": "NursePass#2026"})
        self.assertEqual(login.status_code, 401)

    def test_staff_account_creation_is_facility_scoped(self):
        other = Facility.objects.create(code="B02", name="Branch", group_code="A01")
        self.client.defaults["HTTP_X_FACILITY_CODE"] = "B02"
        response = self.client.post("/api/v1/staff/accounts/", {
            "staff_code": "R100", "username": "reception1", "email": "reception@example.test", "email_confirmed": True,
            "full_name": "Reception Example", "role": "Front office",
        })
        self.assertEqual(response.status_code, 201)
        self.assertEqual(StaffProfile.objects.get(staff_code="R100").facility, other)

    def test_admin_can_edit_staff_profile_without_changing_login_identity(self):
        created = self.client.post("/api/v1/staff/accounts/", {
            "staff_code": "EDIT-01", "username": "staff-edit", "email": "staff-edit@example.test", "email_confirmed": True,
            "full_name": "Staff Original", "designation": "Assistant", "phone": "9800000000", "role": "Nurse",
        })
        self.assertEqual(created.status_code, 201, created.data)

        updated = self.client.patch("/api/v1/staff/accounts/EDIT-01/", {
            "full_name": "Staff Updated", "email": "staff-updated@example.test",
            "designation": "Senior Nurse", "phone": "9811111111",
        }, format="json")
        self.assertEqual(updated.status_code, 200, updated.data)
        self.assertEqual(updated.data["staff_code"], "EDIT-01")
        self.assertEqual(updated.data["username"], "staff-edit")
        self.assertEqual(updated.data["full_name"], "Staff Updated")
        self.assertEqual(updated.data["email"], "staff-updated@example.test")
        profile = StaffProfile.objects.get(staff_code="EDIT-01")
        profile.user.refresh_from_db()
        self.assertEqual(profile.email, "staff-updated@example.test")
        self.assertEqual(profile.user.email, "staff-updated@example.test")
        self.assertEqual(profile.phone, "9811111111")
        self.assertEqual(profile.user.username, "staff-edit")
        self.assertTrue(SecurityAuditEvent.objects.filter(
            action="staff.profile.updated", resource_id="EDIT-01", facility=self.facility,
        ).exists())

    def test_staff_profile_edit_is_facility_scoped_and_rejects_duplicate_email(self):
        created = self.client.post("/api/v1/staff/accounts/", {
            "staff_code": "EDIT-02", "username": "staff-edit-2", "email": "staff-edit-2@example.test", "email_confirmed": True,
            "full_name": "Staff Two", "role": "Nurse",
        })
        self.assertEqual(created.status_code, 201)
        User.objects.create_user("email-owner", email="already-used@example.test")
        duplicate_email = self.client.patch("/api/v1/staff/accounts/EDIT-02/", {
            "email": "already-used@example.test",
        }, format="json")
        self.assertEqual(duplicate_email.status_code, 400)

        Facility.objects.create(code="B02", name="Branch", group_code="A01")
        self.client.defaults["HTTP_X_FACILITY_CODE"] = "B02"
        self.assertEqual(self.client.patch("/api/v1/staff/accounts/EDIT-02/", {
            "full_name": "Wrong Facility",
        }, format="json").status_code, 404)

    def test_ordinary_staff_cannot_create_facility_or_staff(self):
        ordinary = User.objects.create_user("ordinary", password="Pass#2026")
        self.client.force_authenticate(ordinary)
        self.assertEqual(self.client.post("/api/v1/facilities/", {
            "code": "C03", "name": "Denied", "group_code": "A01",
        }).status_code, 403)
        self.assertEqual(self.client.post("/api/v1/staff/accounts/", {}).status_code, 403)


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
        from .sessions import issue_tokens
        facility = Facility.objects.create(code="A01", name="Main", group_code="A01")
        user = User.objects.create_user(username="doc", password="x")
        StaffProfile.objects.create(staff_code="DOC-1", full_name="Doctor", user=user, facility=facility)
        token = issue_tokens(user, "staff").access_token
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
