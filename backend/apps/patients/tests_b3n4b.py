"""Patient correction authorization, privacy and ownership regressions."""
from datetime import date
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import close_old_connections
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core import crypto
from apps.core.errors import AppendOnlyError
from apps.core.models import SecurityAuditEvent
from apps.identity.models import RolePermission, ModulePermission, RolePermissionCustomization
from apps.identity.rbac import sync_rbac
from apps.identity.tests_b3n2 import Fixture, PASSWORD
from apps.patients.models import (Patient, PatientContact, PatientIdentifier, PatientCorrectionHistory,
                                  PatientAddress, Consent)
from apps.patients.services import add_identifier
from apps.portal.models import PatientAccount, OTPChallenge, AssistedVerification, SyntheticPortalProvenance
from apps.portal.otp import keyed
from apps.portal.patient_otp import verified_account_for_phone


@override_settings(PORTAL_FACILITY_CODE="B31", PORTAL_OTP_PROVIDER="",
                   PORTAL_OTP_HMAC_KEY="synthetic-test-hmac-key-at-least-32-characters")
class CorrectionTests(Fixture, TestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.p = self.patient()
        # Hospital administrators need the independently delegated registration.write grant.
        group = self.admin.role_assignments.first().group
        permission = ModulePermission.objects.get(code="registration.write")
        RolePermission.objects.get_or_create(group=group, permission=permission)
        self.client.force_authenticate(self.admin)

    def url(self, suffix=""):
        return f"/api/v1/patients/{self.p.pk}/{suffix}"

    def body(self, changes):
        return {"changes": changes, "reason": "Documented correction"}

    def preview(self, changes):
        cache.clear()
        response = self.client.post(self.url("correction-preview/"), self.body(changes), format="json")
        self.assertEqual(response.status_code, 200, response.data)
        return response.data["confirmation"]

    def apply(self, changes, token=None, password=PASSWORD):
        cache.clear()
        return self.client.patch(self.url(), {**self.body(changes), "confirmation": token,
                                               "password": password}, format="json")

    def test_local_name_and_encrypted_immutable_history(self):
        original = (self.p.pk, self.p.uhid, self.p.registered_facility_id)
        change = {"name_local": "परीक्षण"}
        self.assertEqual(self.apply(change).status_code, 409)
        response = self.apply(change, self.preview(change))
        self.assertEqual(response.status_code, 200, response.data)
        self.p.refresh_from_db()
        self.assertEqual(original, (self.p.pk, self.p.uhid, self.p.registered_facility_id))
        row = PatientCorrectionHistory.objects.get(patient=self.p)
        self.assertNotIn("परीक्षण", row.evidence_encrypted)
        self.assertEqual(json.loads(crypto.decrypt(row.evidence_encrypted))["changes"]["name_local"]["corrected"], "परीक्षण")
        with self.assertRaises(AppendOnlyError):
            row.save()
        with self.assertRaises(AppendOnlyError):
            PatientCorrectionHistory.objects.filter(pk=row.pk).delete()
        with self.assertRaises(AppendOnlyError):
            PatientCorrectionHistory.objects.filter(pk=row.pk).update(outcome="bad")
        self.assertEqual(self.client.get(self.url("corrections/")).status_code, 200)

    def test_sensitive_confirmation_bound_to_values_reason_and_patient_state(self):
        change = {"name": "Corrected Synthetic"}
        self.assertEqual(self.apply(change).status_code, 409)
        token = self.preview(change)
        self.assertEqual(self.apply(change, token, "wrong").status_code, 403)
        self.assertEqual(self.apply({"name": "Different"}, token).status_code, 409)
        self.p.name_local = "Changed"
        self.p.save()
        self.assertEqual(self.apply(change, token).status_code, 409)
        token = self.preview(change)
        self.assertEqual(self.apply(change, token).status_code, 200)
        self.assertEqual(self.apply(change, token).status_code, 409)

    def test_permissions_scope_immutable_fields_and_patch_bypass(self):
        front = self.staff("front", "Front office", self.dept)
        self.client.force_authenticate(front)
        self.assertEqual(self.apply({"name": "Forbidden"}).status_code, 403)
        self.assertEqual(self.client.get(self.url("corrections/")).status_code, 403)
        self.client.force_authenticate(self.admin)
        for field in ("id", "uhid", "registered_facility", "status", "is_restricted", "contacts"):
            self.assertEqual(self.apply({field: "bad"}).status_code, 400, field)
        self.assertEqual(self.client.patch(self.url(), {"name": "Bypass"}, format="json").status_code, 400)
        self.client.credentials(HTTP_X_FACILITY_CODE="B32")
        self.assertEqual(self.apply({"name_local": "X"}).status_code, 403)
        self.client.credentials(HTTP_X_FACILITY_CODE="B31", HTTP_X_DEPARTMENT_CODE="SURG")
        self.client.force_authenticate(self.dept_admin)
        self.assertEqual(self.apply({"name_local": "X"}).status_code, 403)

    def test_restricted_and_merged_are_hidden(self):
        self.p.is_restricted = True
        self.p.save()
        self.assertEqual(self.apply({"name_local": "X"}).status_code, 404)
        self.assertEqual(self.client.get(self.url("corrections/")).status_code, 403)
        self.p.is_restricted = False
        target = Patient.objects.create(uhid="B31-0000002-1", registered_facility=self.facility,
                                        name="Target", sex="F", dob=date(1990, 1, 1))
        self.p.status, self.p.merged_into = Patient.Status.MERGED, target
        self.p.save()
        self.assertEqual(self.apply({"name_local": "X"}).status_code, 404)

    def test_identifier_normalization_duplicate_and_masking(self):
        add_identifier(self.p, "national_id", "AB-१२३४")
        other = Patient.objects.create(uhid="B31-0000002-1", registered_facility=self.facility,
                                      name="Other Synthetic", sex="F", dob=date(1991, 1, 1))
        add_identifier(other, "national_id", "CD-5678")
        row = self.p.identifiers.get()
        change = {"identifier": {"id": row.pk, "kind": "national_id", "value": "cd ५६७८"}}
        self.assertEqual(self.apply(change, self.preview(change)).status_code, 409)
        change["identifier"]["value"] = "EF-9999"
        response = self.apply(change, self.preview(change))
        self.assertEqual(response.status_code, 200, response.data)
        row.refresh_from_db()
        self.assertFalse(row.is_active)
        response = self.client.get(self.url("corrections/"))
        self.assertNotIn("EF-9999", json.dumps(response.data, default=str))
        audit = SecurityAuditEvent.objects.filter(action="patient.identifier.corrected").get()
        self.assertNotIn("EF-9999", str(audit.metadata))

    def test_address_preserves_previous(self):
        old = PatientAddress.objects.create(patient=self.p, street="Old")
        self.assertEqual(self.apply({"address": {"kind": "permanent", "street": "New"}}).status_code, 200)
        old.refresh_from_db()
        self.assertFalse(old.is_current)
        self.assertTrue(self.p.addresses.filter(street="New", is_current=True).exists())

    def test_contact_revokes_ownership_sessions_challenges_and_preserves_provenance(self):
        contact = PatientContact.objects.create(patient=self.p, kind="mobile", value="9800000001",
                                                is_primary=True, is_verified=True)
        user = get_user_model().objects.create_user(username="synthetic-patient")
        account = PatientAccount.objects.create(user=user, patient=self.p, phone=contact.value,
            is_verified=True, phone_verified_at=timezone.now(), consent_at=timezone.now())
        challenge = OTPChallenge.objects.create(purpose="login", contact_key=keyed("contact", contact.value),
            code_digest="x", payload="x", created_at=timezone.now(), expires_at=timezone.now())
        grant = AssistedVerification.objects.create(patient=self.p, facility=self.facility, staff=self.admin,
            ticket_digest="x" * 64, contact_key="y" * 64, reason="identity_review",
            verified_in_person_at=timezone.now(), expires_at=timezone.now())
        provenance = SyntheticPortalProvenance.objects.create(account=account, phone_digest="z" * 64)
        change = {"contact": {"id": contact.pk, "value": "9800000002"}}
        response = self.apply(change, self.preview(change))
        self.assertEqual(response.status_code, 200, response.data)
        account.refresh_from_db()
        user.refresh_from_db()
        challenge.refresh_from_db()
        grant.refresh_from_db()
        contact.refresh_from_db()
        provenance.refresh_from_db()
        self.assertTrue(account.contact_reverification_required)
        self.assertFalse(account.is_verified)
        self.assertIsNone(account.phone_verified_at)
        self.assertGreater(user.session_version, 0)
        self.assertIsNotNone(challenge.consumed_at)
        self.assertIsNotNone(grant.consumed_at)
        self.assertFalse(contact.is_current)
        self.assertEqual(provenance.phone_digest, "z" * 64)
        self.assertIsNone(verified_account_for_phone("9800000001"))
        self.assertIsNone(verified_account_for_phone("9800000002"))

    def test_contact_conflict_and_department_only_denied(self):
        contact = PatientContact.objects.create(patient=self.p, kind="mobile", value="9800000001", is_primary=True)
        other = Patient.objects.create(uhid="B31-0000002-1", registered_facility=self.facility,
                                       name="Other", sex="F", dob=date(1991, 1, 1))
        PatientContact.objects.create(patient=other, kind="mobile", value="9800000002", is_primary=True)
        change = {"contact": {"id": contact.pk, "value": "9800000002"}}
        self.assertEqual(self.apply(change, self.preview(change)).status_code, 409)
        self.client.force_authenticate(self.dept_admin)
        self.client.credentials(HTTP_X_FACILITY_CODE="B31", HTTP_X_DEPARTMENT_CODE="MED")
        self.assertEqual(self.client.post(self.url("correction-preview/"), self.body(change), format="json").status_code, 403)

    def test_custom_grants_and_default_roles_preserved(self):
        codes = ["registration.correct_patient", "registration.correct_patient_identifier",
                 "registration.read_correction_history", "registration.correct_patient_contact"]
        self.assertEqual(RolePermission.objects.filter(group__name="Hospital administrator",
            permission__code__in=codes).count(), 4)
        self.assertFalse(RolePermission.objects.filter(group__name="Front office", permission__code__in=codes).exists())
        group = self.admin.role_assignments.first().group
        RolePermissionCustomization.objects.create(group=group, customized_by=self.root)
        RolePermission.objects.filter(group=group, permission__code=codes[0]).delete()
        sync_rbac()
        self.assertFalse(RolePermission.objects.filter(group=group, permission__code=codes[0]).exists())


@override_settings(PORTAL_OTP_PROVIDER="")
class ConcurrentCorrectionTests(Fixture, TransactionTestCase):
    def test_single_confirmation_cannot_be_applied_twice_concurrently(self):
        patient = self.patient()
        group = self.admin.role_assignments.first().group
        RolePermission.objects.get_or_create(group=group, permission=ModulePermission.objects.get(code="registration.write"))
        self.client.force_authenticate(self.admin)
        body = {"changes": {"name": "Corrected synthetic"}, "reason": "Documented correction"}
        url = f"/api/v1/patients/{patient.pk}/"
        cache.clear()
        preview = self.client.post(url + "correction-preview/", body, format="json")
        self.assertEqual(preview.status_code, 200, preview.data)
        body.update(confirmation=preview.data["confirmation"], password=PASSWORD)
        barrier = Barrier(2)
        actor_id = self.admin.pk

        def submit():
            close_old_connections()
            try:
                client = APIClient(HTTP_X_FACILITY_CODE="B31")
                client.force_authenticate(get_user_model().objects.get(pk=actor_id))
                barrier.wait(timeout=10)
                return client.patch(url, body, format="json").status_code
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _: submit(), range(2)))
        self.assertEqual(sorted(results), [200, 409])
        self.assertEqual(PatientCorrectionHistory.objects.filter(patient=patient).count(), 1)
