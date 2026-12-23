"""PostgreSQL regressions for independent patient merge approval."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from threading import Barrier

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import close_old_connections
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.errors import AppendOnlyError
from apps.core.models import SecurityAuditEvent
from apps.identity.models import RolePermission, RolePermissionCustomization, ModulePermission
from apps.identity.rbac import sync_rbac
from apps.identity.tests_b3n2 import Fixture, PASSWORD
from apps.patients.models import Patient, PatientMerge, PatientMergeRequest, PatientContact, PatientCorrectionHistory, Consent
from apps.patients.services import register_patient, add_identifier, DuplicatePatientError
from apps.portal.models import PatientAccount, OTPChallenge, AssistedVerification
from apps.portal.otp import keyed
from apps.scheduling import services as scheduling
from apps.scheduling.models import Appointment
from apps.scheduling.scope import SchedulingScope


@override_settings(PORTAL_OTP_HMAC_KEY="synthetic-test-hmac-key-at-least-32-characters")
class MergeTests(Fixture, TestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.reviewer = self.staff("reviewer", "Hospital administrator")
        self.source = self.patient()
        self.canonical = register_patient(facility=self.facility, registered_by=None,
            data={"name": "Synthetic canonical", "sex": "F", "dob": date(1991, 2, 2)})
        self.client.force_authenticate(self.admin)
        self.base = f"/api/v1/patients/{self.source.pk}/"
        self.body = {"canonical_id": str(self.canonical.pk), "reason": "Identity reviewed in person"}

    def preview(self):
        cache.clear()
        return self.client.post(self.base + "merge-preview/", self.body, format="json")

    def submit(self, preview=None, password=PASSWORD):
        if preview is None:
            preview = self.preview().data
        cache.clear()
        return self.client.post(self.base + "merge-requests/", {**self.body,
            "confirmation": preview.get("confirmation"), "password": password}, format="json")

    def approval_preview(self, request_id):
        cache.clear()
        return self.client.post(f"/api/v1/patients/merge-requests/{request_id}/preview/", {}, format="json")

    def approve(self, request_id, token, password=PASSWORD):
        cache.clear()
        return self.client.post(f"/api/v1/patients/merge-requests/{request_id}/approve/",
            {"confirmation": token, "password": password}, format="json")

    def test_two_individual_passwords_preserve_history_and_revoke(self):
        original = (self.source.pk, self.source.uhid, self.canonical.pk, self.canonical.uhid)
        consent = Consent.objects.create(patient=self.source, kind="treatment_and_data",
            text_version="1", granted_at=timezone.now())
        correction = PatientCorrectionHistory.objects.create(patient=self.source, actor=self.admin,
            facility=self.facility, version=1, fields=["name"], evidence_encrypted="synthetic-evidence")
        contact = PatientContact.objects.create(patient=self.source, kind="mobile", value="9800000001")
        challenge = OTPChallenge.objects.create(purpose="link", contact_key=keyed("contact", contact.value),
            code_digest="x", payload="x", created_at=timezone.now(), expires_at=timezone.now())
        grant = AssistedVerification.objects.create(patient=self.source, facility=self.facility, staff=self.admin,
            ticket_digest="x"*64, contact_key="y"*64, reason="identity_review",
            verified_in_person_at=timezone.now(), expires_at=timezone.now()+timedelta(minutes=5))
        slot = self.slot()
        appointment = Appointment.objects.create(patient=self.source, slot=slot, practitioner=self.practitioner,
            appointment_date=slot.start_at.date(), session_ends_at=slot.end_at, status="completed")
        p = self.preview()
        self.assertEqual(p.status_code, 200, p.data)
        self.assertFalse(p.data["blockers"])
        self.assertEqual(self.submit(p.data, "wrong").status_code, 403)
        r = self.submit(p.data)
        self.assertEqual(r.status_code, 200, r.data)
        rid = r.data["request_id"]
        self.assertEqual(self.approval_preview(rid).status_code, 403)
        self.client.force_authenticate(self.reviewer)
        preview = self.approval_preview(rid)
        self.assertEqual(preview.status_code, 200, preview.data)
        token = preview.data["confirmation"]
        self.assertEqual(self.approve(rid, token, "wrong").status_code, 403)
        response = self.approve(rid, token)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(self.approve(rid, token).status_code, 409)
        self.source.refresh_from_db()
        self.canonical.refresh_from_db()
        appointment.refresh_from_db()
        challenge.refresh_from_db()
        grant.refresh_from_db()
        consent.refresh_from_db()
        correction.refresh_from_db()
        self.assertEqual(original, (self.source.pk, self.source.uhid, self.canonical.pk, self.canonical.uhid))
        self.assertEqual(self.source.merged_into, self.canonical)
        self.assertEqual(appointment.patient_id, self.source.pk)
        self.assertEqual(consent.patient_id, self.source.pk)
        self.assertEqual(correction.patient_id, self.source.pk)
        self.assertIsNotNone(challenge.consumed_at)
        self.assertIsNotNone(grant.consumed_at)
        merge = PatientMerge.objects.get(request_id=rid)
        with self.assertRaises(AppendOnlyError):
            merge.save()
        with self.assertRaises(AppendOnlyError):
            PatientMerge.objects.filter(pk=merge.pk).delete()
        self.assertEqual(self.client.get(self.base + "merge-history/").status_code, 200)
        self.assertTrue(SecurityAuditEvent.objects.filter(action="patient.merge.executed").exists())
        lookup = self.client.get("/api/v1/patients/merge-history/lookup/", {"uhid": self.source.uhid})
        self.assertEqual(lookup.status_code, 200, lookup.data)
        self.assertEqual(lookup.data["canonical_id"], str(self.canonical.pk))
        self.assertEqual(lookup.data["status"], "merged")
        reverse_attempt = self.client.post(f"/api/v1/patients/{self.canonical.pk}/merge-preview/",
            {"canonical_id": str(self.source.pk), "reason": "Synthetic circular attempt"}, format="json")
        self.assertEqual(reverse_attempt.status_code, 403)
        with self.assertRaises(DuplicatePatientError):
            register_patient(facility=self.facility, registered_by=None,
                data={"name": self.source.name, "sex": self.source.sex, "dob": self.source.dob})

    def test_scope_and_restricted_visibility(self):
        for user in (self.doctor, self.dept_admin, self.root):
            self.client.force_authenticate(user)
            self.assertEqual(self.preview().status_code, 403)
        self.client.force_authenticate(self.admin)
        self.client.credentials(HTTP_X_FACILITY_CODE="B32")
        self.assertEqual(self.preview().status_code, 403)
        self.client.credentials(HTTP_X_FACILITY_CODE="B31")
        self.canonical.is_restricted = True
        self.canonical.save()
        self.assertEqual(self.preview().status_code, 403)
        self.source.is_restricted = True
        self.source.save()
        self.assertEqual(self.client.get(self.base + "duplicates/").status_code, 403)

    def test_foreign_patient_and_restricted_historical_lookup_are_private(self):
        foreign = register_patient(facility=self.other, registered_by=None,
            data={"name": "Foreign synthetic", "sex": "F", "dob": date(1992, 1, 1)})
        self.body["canonical_id"] = str(foreign.pk)
        self.assertEqual(self.preview().status_code, 403)
        self.source.status = Patient.Status.MERGED
        self.source.merged_into = self.canonical
        self.source.is_restricted = True
        self.source.save()
        lookup = self.client.get("/api/v1/patients/merge-history/lookup/", {"uhid": self.source.uhid})
        self.assertEqual(lookup.status_code, 404)

    def test_source_account_and_identifier_conflicts_block(self):
        add_identifier(self.source, "national_id", "AA1234")
        add_identifier(self.canonical, "national_id", "BB1234")
        user = get_user_model().objects.create_user(username="patient")
        PatientAccount.objects.create(user=user, patient=self.source, phone="9800000001", consent_at=timezone.now())
        p = self.preview()
        self.assertEqual(p.status_code, 200, p.data)
        self.assertIsNone(p.data["confirmation"])
        self.assertEqual(len(p.data["blockers"]), 2)
        self.assertFalse(PatientMerge.objects.exists())

    def test_active_booking_and_hold_block(self):
        slot = self.slot()
        row = Appointment.objects.create(patient=self.canonical, slot=slot, practitioner=self.practitioner,
            appointment_date=slot.start_at.date(), session_ends_at=slot.end_at, status="held",
            hold_expires_at=timezone.now()+timedelta(minutes=10))
        self.assertIsNone(self.preview().data["confirmation"])
        row.status = "booked"
        row.save()
        self.assertIsNone(self.preview().data["confirmation"])

    def test_stale_patient_and_revoked_requester_invalidate_approval(self):
        rid = self.submit().data["request_id"]
        self.client.force_authenticate(self.reviewer)
        token = self.approval_preview(rid).data["confirmation"]
        self.source.name_local = "Changed"
        self.source.save()
        self.assertEqual(self.approve(rid, token).status_code, 409)
        self.source.name_local = ""
        self.source.save()
        self.client.force_authenticate(self.admin)
        rid = self.submit().data["request_id"]
        self.client.force_authenticate(self.reviewer)
        token = self.approval_preview(rid).data["confirmation"]
        assignment = self.admin.role_assignments.first()
        assignment.revoked_at = timezone.now()
        assignment.save(update_fields=["revoked_at"])
        self.assertEqual(self.approve(rid, token).status_code, 403)

    def test_replay_expiry_self_merge_and_changed_reason(self):
        self.body["canonical_id"] = str(self.source.pk)
        self.assertEqual(self.preview().status_code, 409)
        self.body["canonical_id"] = str(self.canonical.pk)
        p = self.preview().data
        self.body["reason"] = "Different reason"
        self.assertEqual(self.submit(p).status_code, 409)
        self.body["reason"] = "Identity reviewed in person"
        rid = self.submit(p).data["request_id"]
        self.client.force_authenticate(self.reviewer)
        token = self.approval_preview(rid).data["confirmation"]
        from apps.core.models import LifecycleConfirmation
        LifecycleConfirmation.objects.filter(actor=self.reviewer).update(expires_at=timezone.now()-timedelta(seconds=1))
        self.assertEqual(self.approve(rid, token).status_code, 409)

    def test_shared_phone_suggests_without_blocking_registration(self):
        PatientContact.objects.create(patient=self.source, kind="mobile", value="9800000002")
        PatientContact.objects.create(patient=self.canonical, kind="mobile", value="9800000002")
        matches = self.client.get(self.base + "duplicates/")
        self.assertEqual(matches.status_code, 200)
        self.assertIn(str(self.canonical.pk), [p["id"] for p in matches.data["candidates"]])
        self.assertIsNotNone(self.preview().data["confirmation"])

    def test_customized_roles_preserved_and_no_reversal_endpoint(self):
        group = self.admin.role_assignments.first().group
        RolePermissionCustomization.objects.create(group=group, customized_by=self.root)
        RolePermission.objects.filter(group=group, permission__code="registration.merge_patient").delete()
        sync_rbac()
        self.assertEqual(self.preview().status_code, 403)
        self.assertEqual(self.client.post(self.base + "reverse/", {}).status_code, 404)


@override_settings(PORTAL_OTP_HMAC_KEY="synthetic-test-hmac-key-at-least-32-characters")
class ConcurrentMergeTests(Fixture, TransactionTestCase):
    def test_booking_and_merge_cannot_both_succeed(self):
        cache.clear()
        source = self.patient()
        canonical = register_patient(facility=self.facility, registered_by=None,
            data={"name": "Canonical synthetic", "sex": "F", "dob": date(1991, 1, 1)})
        reviewer = self.staff("reviewer", "Hospital administrator")
        slot = self.slot()
        self.client.force_authenticate(self.admin)
        base = f"/api/v1/patients/{source.pk}/"
        body = {"canonical_id": str(canonical.pk), "reason": "Identity reviewed in person"}
        p = self.client.post(base+"merge-preview/", body, format="json")
        self.assertEqual(p.status_code, 200, p.data)
        r = self.client.post(base+"merge-requests/", {**body, "confirmation": p.data["confirmation"], "password": PASSWORD}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        rid = r.data["request_id"]
        self.client.force_authenticate(reviewer)
        p = self.client.post(f"/api/v1/patients/merge-requests/{rid}/preview/", {}, format="json")
        self.assertEqual(p.status_code, 200, p.data)
        token = p.data["confirmation"]
        barrier = Barrier(2)
        def approve():
            close_old_connections()
            try:
                c = APIClient(HTTP_X_FACILITY_CODE="B31")
                c.force_authenticate(get_user_model().objects.get(pk=reviewer.pk))
                barrier.wait(timeout=10)
                return c.post(f"/api/v1/patients/merge-requests/{rid}/approve/",
                    {"confirmation": token, "password": PASSWORD}, format="json").status_code == 200
            finally:
                close_old_connections()
        def book():
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                scheduling.book(source.pk, slot.pk, scope=SchedulingScope(self.facility.pk, actor=self.root, permission="appointments.write"))
                return True
            except scheduling.BookingError:
                return False
            finally:
                close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:
            a, b = pool.submit(approve), pool.submit(book)
            merged, booked = a.result(timeout=30), b.result(timeout=30)
        self.assertNotEqual(merged, booked)
