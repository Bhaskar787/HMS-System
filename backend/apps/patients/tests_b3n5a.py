"""B3N5A patient visibility, merge Admin and portal cancellation regressions."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Event

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import close_old_connections, transaction
from django.test import TestCase, TransactionTestCase, RequestFactory, override_settings
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from apps.core.models import SecurityAuditEvent
from apps.core.modules import set_module_enabled
from apps.identity.sessions import issue_tokens, revoke_user_sessions
from apps.identity.tests_b3n2 import Fixture, PASSWORD
from apps.patients.models import Patient, PatientMerge, Consent, PatientContact
from apps.patients.services import register_patient
from apps.portal.models import PatientAccount
from apps.portal import lifecycle_services
from apps.scheduling import services as scheduling
from apps.scheduling.models import Appointment
from apps.scheduling.scope import patient_scope


class PatientAccessTests(Fixture, TestCase):
    def test_department_cannot_infer_access_from_registration_or_visits(self):
        patient = self.patient()
        Patient.objects.filter(pk=patient.pk).update(created_by=self.dept_admin)
        slot = self.slot()
        Appointment.objects.create(patient=patient, slot=slot, practitioner=self.practitioner,
            appointment_date=slot.start_at.date(), session_ends_at=slot.end_at, status=Appointment.Status.BOOKED)
        self.client.force_authenticate(self.dept_admin)
        self.client.credentials(HTTP_X_FACILITY_CODE="B31", HTTP_X_DEPARTMENT_CODE="MED")
        for url in ("/api/v1/patients/", "/api/v1/patients/search/",
                    f"/api/v1/patients/{patient.pk}/"):
            self.assertEqual(self.client.get(url).status_code, 403, url)
        self.assertEqual(self.client.get("/api/v1/patients/", {"uhid": patient.uhid}).status_code, 403)
        from uuid import uuid4
        for patient_id in (patient.pk, uuid4()):
            self.assertEqual(self.client.patch(f"/api/v1/patients/{patient_id}/", {}, format="json").status_code, 403)
        self.assertEqual(self.client.get(f"/api/v1/patients/{patient.pk}/corrections/").status_code, 403)
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.client.get(f"/api/v1/patients/{patient.pk}/").status_code, 200)

    def test_restricted_and_merged_remain_hidden_from_facility_readers(self):
        target = self.patient()
        source = register_patient(facility=self.facility, registered_by=None,
            data={"name": "Synthetic merged", "sex": "F", "dob": date(1991, 1, 1)})
        source.status, source.merged_into = Patient.Status.MERGED, target
        source.save()
        target.is_restricted = True
        target.save(update_fields=["is_restricted"])
        self.client.force_authenticate(self.admin)
        for patient in (source, target):
            self.assertEqual(self.client.get(f"/api/v1/patients/{patient.pk}/").status_code, 404)
        self.assertEqual(self.client.get("/api/v1/patients/", {"uhid": source.uhid}).data["count"], 0)

    def test_merge_admin_requires_explicit_history_and_hides_restricted(self):
        from django.contrib import admin
        from apps.patients.admin import PatientMergeAdmin
        a = self.patient()
        b = register_patient(facility=self.facility, registered_by=None,
            data={"name": "Synthetic source", "sex": "F", "dob": date(1992, 1, 1)})
        row = PatientMerge.objects.create(survivor=a, merged_patient=b, requested_by=self.admin,
            approved_by=self.root, reason="synthetic", merged_at=timezone.now())
        model_permission = Permission.objects.get(content_type__app_label="patients", codename="view_patientmerge")
        for user in (self.admin, self.dept_admin):
            user.is_staff = True
            user.save(update_fields=["is_staff"])
            user.user_permissions.add(model_permission)
        model_admin = PatientMergeAdmin(PatientMerge, admin.site)
        req = RequestFactory().get("/", HTTP_X_FACILITY_CODE="B31")
        req.user = self.dept_admin
        self.assertFalse(model_admin.has_view_permission(req))
        self.assertFalse(model_admin.get_queryset(req).exists())
        req.user = self.admin
        self.assertTrue(model_admin.has_view_permission(req))
        self.assertTrue(model_admin.get_queryset(req).filter(pk=row.pk).exists())
        self.assertFalse(model_admin.has_add_permission(req))
        self.assertFalse(model_admin.has_change_permission(req))
        self.assertFalse(model_admin.has_delete_permission(req))
        self.assertIsNone(model_admin.actions)
        Patient.objects.filter(pk=b.pk).update(is_restricted=True)
        self.assertFalse(model_admin.get_queryset(req).filter(pk=row.pk).exists())

    def test_merge_admin_requires_django_view_permission(self):
        from django.contrib import admin
        from apps.patients.admin import PatientMergeAdmin
        req = RequestFactory().get("/", HTTP_X_FACILITY_CODE="B31")
        req.user = self.admin
        self.assertFalse(PatientMergeAdmin(PatientMerge, admin.site).has_view_permission(req))

    def test_merge_admin_direct_urls_and_mutations(self):
        from django.urls import reverse
        a = self.patient()
        b = register_patient(facility=self.facility, registered_by=None,
            data={"name": "Synthetic admin source", "sex": "F", "dob": date(1993, 1, 1)})
        row = PatientMerge.objects.create(survivor=a, merged_patient=b, requested_by=self.admin,
            approved_by=self.root, reason="synthetic secret", snapshot={"secret": "private-snapshot-marker"}, merged_at=timezone.now())
        perm = Permission.objects.get(content_type__app_label="patients", codename="view_patientmerge")
        for user in (self.admin, self.dept_admin):
            user.is_staff = True
            user.save(update_fields=["is_staff"])
            user.user_permissions.add(perm)
        listing = reverse("admin:patients_patientmerge_changelist")
        detail = reverse("admin:patients_patientmerge_change", args=[row.pk])
        self.client.force_login(self.dept_admin)
        headers = {"HTTP_X_FACILITY_CODE": "B31"}
        self.assertEqual(self.client.get(listing, {"q": a.uhid}, **headers).status_code, 403)
        self.assertEqual(self.client.get(detail, **headers).status_code, 403)
        self.client.force_login(self.admin)
        response = self.client.get(detail, **headers)
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "synthetic secret")
        self.assertNotContains(response, "private-snapshot-marker")
        self.assertEqual(self.client.post(detail, {"_save": "Save"}, **headers).status_code, 403)
        self.assertEqual(self.client.post(reverse("admin:patients_patientmerge_add"), {}, **headers).status_code, 403)
        self.assertEqual(self.client.post(reverse("admin:patients_patientmerge_delete", args=[row.pk]),
            {"post": "yes"}, **headers).status_code, 403)


@override_settings(PORTAL_FACILITY_CODE="B31", PORTAL_OTP_PROVIDER="")
class PortalCancellationTests(Fixture, TransactionTestCase):
    def setUp(self):
        super().setUp()
        set_module_enabled(self.facility, "portal", True)
        self.p = self.patient()
        self.phone = "9800000001"
        PatientContact.objects.create(patient=self.p, kind="mobile", value=self.phone,
            value_normalized=self.phone, belongs_to="self", is_current=True, is_verified=True)
        user = get_user_model().objects.create_user(username="synthetic-portal")
        self.account = PatientAccount.objects.create(user=user, patient=self.p, phone=self.phone,
            is_verified=True, phone_verified_at=timezone.now(), consent_at=timezone.now())
        self.consent = Consent.objects.create(patient=self.p, kind=Consent.Kind.PORTAL_LINK,
            text_version="test", granted_at=timezone.now())
        slot = self.slot()
        self.appt = Appointment.objects.create(patient=self.p, slot=slot, practitioner=self.practitioner,
            appointment_date=slot.start_at.date(), session_ends_at=slot.end_at, status=Appointment.Status.BOOKED)
        self.scope = patient_scope(self.account)
        self.front = self.staff("front", "Front office")
        self.request = RequestFactory().get("/", HTTP_X_FACILITY_CODE="B31")
        self.request.user = self.front
        self.receipt = lifecycle_services.preview(self.request, "consent", self.consent.pk, "withdraw")["confirmation"]

    def withdraw(self):
        return lifecycle_services.apply(self.request, "consent", self.consent.pk, "withdraw",
            confirmation=self.receipt, reason="patient_request", confirmed=True, password=PASSWORD)

    def test_authorized_cancel_once_and_stale_session_denied(self):
        scheduling.cancel(self.appt.pk, "synthetic", scope=self.scope)
        with self.assertRaises(scheduling.BookingError):
            scheduling.cancel(self.appt.pk, "synthetic", scope=self.scope)
        self.assertEqual(SecurityAuditEvent.objects.filter(action="appointment.cancel", result="success").count(), 1)
        revoke_user_sessions(self.account.user_id)
        with self.assertRaises(PermissionDenied):
            scheduling.cancel(self.appt.pk, "synthetic", scope=self.scope)

    def test_withdrawal_invalidates_stale_scope_and_session(self):
        token = issue_tokens(self.account.user, "patient")
        self.withdraw()
        with self.assertRaises(PermissionDenied):
            scheduling.cancel(self.appt.pk, "synthetic", scope=self.scope)
        self.appt.refresh_from_db()
        self.account.user.refresh_from_db()
        self.assertEqual(self.appt.status, Appointment.Status.BOOKED)
        self.assertNotEqual(self.account.user.session_version, token["session_version"])
        self.assertFalse(SecurityAuditEvent.objects.filter(action="appointment.cancel", result="success").exists())

    def test_contact_ownership_rechecked(self):
        PatientContact.objects.filter(patient=self.p).update(is_verified=False)
        with self.assertRaises(PermissionDenied):
            scheduling.cancel(self.appt.pk, "synthetic", scope=self.scope)

    def test_withdrawal_wins_concurrent_cancel(self):
        started = Event()
        def cancel():
            close_old_connections()
            try:
                started.set()
                try:
                    scheduling.cancel(self.appt.pk, "synthetic", scope=self.scope)
                    return "cancelled"
                except PermissionDenied:
                    return "denied"
            finally:
                close_old_connections()
        with ThreadPoolExecutor(max_workers=1) as pool:
            with transaction.atomic():
                PatientAccount.objects.select_for_update().get(pk=self.account.pk)
                future = pool.submit(cancel)
                self.assertTrue(started.wait(5))
                self.withdraw()
            self.assertEqual(future.result(timeout=10), "denied")
        self.appt.refresh_from_db()
        self.assertEqual(self.appt.status, Appointment.Status.BOOKED)

    def test_cancel_wins_concurrent_withdrawal(self):
        started = Event()
        def withdraw():
            close_old_connections()
            try:
                started.set()
                return self.withdraw()["state"]
            finally:
                close_old_connections()
        with ThreadPoolExecutor(max_workers=1) as pool:
            with transaction.atomic():
                PatientAccount.objects.select_for_update().get(pk=self.account.pk)
                future = pool.submit(withdraw)
                self.assertTrue(started.wait(5))
                scheduling.cancel(self.appt.pk, "synthetic", scope=self.scope)
            self.assertEqual(future.result(timeout=10), "withdrawn")
        self.appt.refresh_from_db()
        self.assertEqual(self.appt.status, Appointment.Status.CANCELLED)
