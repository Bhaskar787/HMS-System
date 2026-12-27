from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, timedelta
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import close_old_connections, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.test import APIRequestFactory

from apps.identity.models import PractitionerProfile, RoleAssignment, StaffProfile
from apps.patients.models import Consent, Patient
from . import lifecycle
from .errors import AppendOnlyError
from .models import Department, Facility, LifecycleConfirmation, SecurityAuditEvent


class LifecycleFixture:
    def setUp(self):
        super().setUp()
        from apps.core.modules import sync_module_catalog
        sync_module_catalog()
        self.user = get_user_model().objects.create_superuser(
            username="lifecycle-root", password="Test-only-password-97")
        self.facility = Facility.objects.create(code="A01", name="Test hospital", group_code="A01")
        self.other = Facility.objects.create(code="B02", name="Other hospital", group_code="B02")
        self.factory = APIRequestFactory()
        # Test-only policy exercises authorization without deleting any records.
        def authorize(request, resource, facility, department):
            if resource.pk != facility.pk or department is not None:
                raise PermissionDenied("Outside scope.")

        self.policy = lifecycle.HardDeletePolicy(
            model=Facility, permission="admin.write", authorize=authorize,
            inspect_locked=lambda resource, facility, department: {"name": resource.name, "active": resource.is_active},
            audit_action="test.lifecycle",
            preview=lambda resource, facility, department: ["Test dependency summary"],
        )
        self.registry = patch.object(lifecycle, "HARD_DELETE_POLICIES", {Facility: self.policy})
        self.registry.start()
        self.addCleanup(self.registry.stop)

    def request_for(self, user=None):
        request = self.factory.get("/", HTTP_X_FACILITY_CODE="A01")
        request.user = user or self.user
        return request

    def issue(self):
        preview = lifecycle.preview_hard_delete(self.request_for(), model=Facility, resource_id=self.facility.pk)
        return lifecycle.issue_hard_delete_confirmation(
            self.request_for(), model=Facility, resource_id=self.facility.pk,
            reason="erroneous_record", password="Test-only-password-97", preview_receipt=preview["receipt"])

    def consume(self, token, **overrides):
        values = dict(model=Facility, resource_id=self.facility.pk, reason="erroneous_record",
                      typed_confirmation="DELETE", token=token)
        values.update(overrides)
        with transaction.atomic():
            with lifecycle.confirmed_hard_delete(self.request_for(), **values):
                pass


class LifecycleSecurityTests(LifecycleFixture, TestCase):
    def test_no_production_policy_is_enabled(self):
        with patch.object(lifecycle, "HARD_DELETE_POLICIES", {}), self.assertRaises(PermissionDenied):
            self.issue()

    def test_permission_scope_and_reauthentication(self):
        ordinary = get_user_model().objects.create_user(username="ordinary", password="test-password")
        with self.assertRaises(PermissionDenied):
            lifecycle.issue_hard_delete_confirmation(
                self.request_for(ordinary), model=Facility, resource_id=self.facility.pk,
                reason="erroneous_record", password="test-password", preview_receipt="")
        with self.assertRaises(PermissionDenied):
            lifecycle.issue_hard_delete_confirmation(
                self.request_for(), model=Facility, resource_id=self.other.pk,
                reason="erroneous_record", password="Test-only-password-97", preview_receipt="")
        preview = lifecycle.preview_hard_delete(self.request_for(), model=Facility, resource_id=self.facility.pk)
        with self.assertRaises(PermissionDenied):
            lifecycle.issue_hard_delete_confirmation(
                self.request_for(), model=Facility, resource_id=self.facility.pk,
                reason="erroneous_record", password="wrong", preview_receipt=preview["receipt"])

    def test_preview_must_be_valid_and_current_before_confirmation(self):
        preview = lifecycle.preview_hard_delete(self.request_for(), model=Facility, resource_id=self.facility.pk)
        self.assertEqual(preview["dependencies"], ["Test dependency summary"])
        Facility.objects.filter(pk=self.facility.pk).update(name="Changed")
        for receipt in ("invalid", preview["receipt"]):
            with self.assertRaises(lifecycle.LifecycleConflict):
                lifecycle.issue_hard_delete_confirmation(
                    self.request_for(), model=Facility, resource_id=self.facility.pk,
                    reason="erroneous_record", password="Test-only-password-97", preview_receipt=receipt)

    def test_confirmation_required_and_bound_to_reason(self):
        token = self.issue()
        with self.assertRaises(ValidationError):
            self.consume(token, typed_confirmation="")
        with self.assertRaises(ValidationError):
            self.consume(token, reason="")
        with self.assertRaises(lifecycle.LifecycleConflict):
            self.consume(token, reason="duplicate_record")

    def test_expired_and_reused_confirmation(self):
        token = self.issue()
        LifecycleConfirmation.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        with self.assertRaises(lifecycle.LifecycleConflict):
            self.consume(token)
        token = self.issue()
        self.consume(token)
        with self.assertRaises(lifecycle.LifecycleConflict):
            self.consume(token)
        self.assertEqual(SecurityAuditEvent.objects.filter(action="lifecycle.hard_delete").count(), 1)

    def test_resource_binding_and_changed_state(self):
        token = self.issue()
        with self.assertRaises(PermissionDenied):
            self.consume(token, resource_id=self.other.pk)
        Facility.objects.filter(pk=self.facility.pk).update(name="Changed")
        with self.assertRaises(lifecycle.LifecycleConflict):
            self.consume(token)

    def test_confirmation_cannot_move_to_another_authorized_resource(self):
        policy = replace(self.policy, authorize=lambda *args: None)
        with patch.object(lifecycle, "HARD_DELETE_POLICIES", {Facility: policy}):
            token = self.issue()
            with self.assertRaises(lifecycle.LifecycleConflict):
                self.consume(token, resource_id=self.other.pk)

    def test_changed_dependencies_invalidate_confirmation(self):
        def inspect(resource, facility, department):
            rows = Department.objects.select_for_update().filter(facility=resource).order_by("pk")
            return {"departments": [str(row.pk) for row in rows]}

        policy = replace(self.policy, inspect_locked=inspect)
        with patch.object(lifecycle, "HARD_DELETE_POLICIES", {Facility: policy}):
            token = self.issue()
            Department.objects.create(facility=self.facility, code="D01", name="Test department")
            with self.assertRaises(lifecycle.LifecycleConflict):
                self.consume(token)

    def test_deactivated_actor_cannot_consume_with_stale_user(self):
        token = self.issue()
        get_user_model().objects.filter(pk=self.user.pk).update(is_active=False)
        with self.assertRaises(PermissionDenied):
            self.consume(token)

    def test_failed_mutation_rolls_back_confirmation_and_audit(self):
        token = self.issue()
        with self.assertRaises(RuntimeError), transaction.atomic():
            with lifecycle.confirmed_hard_delete(
                self.request_for(), model=Facility, resource_id=self.facility.pk,
                reason="erroneous_record", typed_confirmation="DELETE", token=token,
            ):
                raise RuntimeError("Operation failed")
        self.consume(token)

    def test_consent_history_and_bulk_mutations_are_protected(self):
        patient = Patient.objects.create(
            registered_facility=self.facility, uhid="A01-0000001-7", name="Test patient",
            sex="U", dob=date(1990, 1, 1))
        consent = Consent.objects.create(patient=patient, kind="portal_link", text_version="v1",
                                         granted_at=timezone.now(), captured_by=self.user)
        with self.assertRaises(ProtectedError):
            patient.delete()
        with self.assertRaises(AppendOnlyError):
            Consent.objects.filter(pk=consent.pk).update(text_version="changed")
        with self.assertRaises(AppendOnlyError):
            Consent.objects.bulk_update([consent], ["text_version"])
        with self.assertRaises(AppendOnlyError):
            Consent.objects.bulk_create([consent])
        consent.withdraw()
        consent.withdrawn_at = None
        with self.assertRaises(AppendOnlyError):
            consent.save()

    def test_staff_practitioner_and_role_history_protected(self):
        from django.contrib.auth.models import Group
        staff = StaffProfile.objects.create(user=self.user, staff_code="TEST-1",
                                            full_name="Test staff", facility=self.facility)
        PractitionerProfile.objects.create(staff=staff, council="NMC", registration_no="TEST-1")
        group = Group.objects.create(name="Test role")
        assignment = RoleAssignment.objects.create(user=self.user, group=group, facility=self.facility,
                                                   valid_from=timezone.localdate())
        with self.assertRaises(ProtectedError):
            staff.delete()
        with self.assertRaises(ProtectedError):
            self.user.delete()
        with self.assertRaises(AppendOnlyError):
            RoleAssignment.objects.filter(pk=assignment.pk).delete()
        with self.assertRaises(AppendOnlyError):
            RoleAssignment.objects.filter(pk=assignment.pk).update(group=group)

    def test_global_admin_requires_system_superuser_even_with_model_permissions(self):
        from django.contrib.auth.models import Permission
        user = get_user_model().objects.create_user(username="staff", is_staff=True)
        user.user_permissions.add(*Permission.objects.filter(content_type__app_label="auth", codename="view_group"))
        self.client.force_login(user)
        self.assertEqual(self.client.get("/admin/auth/group/").status_code, 403)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get("/admin/auth/group/").status_code, 200)


class LifecycleConcurrencyTests(LifecycleFixture, TransactionTestCase):
    def test_only_one_concurrent_consumer_succeeds(self):
        token = self.issue()
        barrier = Barrier(2)

        def attempt():
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                self.consume(token)
                return "success"
            except lifecycle.LifecycleConflict:
                return "conflict"
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda _: attempt(), range(2)))
        self.assertCountEqual(outcomes, ["success", "conflict"])
