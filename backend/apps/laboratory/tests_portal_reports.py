"""Patient report access through the actual isolated local OTP and publication APIs."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from django.conf import settings
from django.core.cache import cache
from django.db import close_old_connections, connections
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.core.models import SecurityAuditEvent
from apps.core.modules import set_module_enabled
from apps.patients.models import Consent
from apps.portal.local_sms import LOCAL_PROVIDER, retrieve_local_code

from .models import LabReportArtifact
from .tests import client_for, staff
from .tests_orders import ORDER_SETTINGS, synthetic_patient
from .tests_publication import PublicationFixtures

PORTAL = "/api/v1/portal/"
REPORTS = PORTAL + "lab-reports/"
PORTAL_SETTINGS = {
    **ORDER_SETTINGS,
    "HMS_ENVIRONMENT": "development",
    "PORTAL_FACILITY_CODE": "A01",
    "PORTAL_OTP_PROVIDER": LOCAL_PROVIDER,
    "PORTAL_SYNTHETIC_LAB_REPORTS_ENABLED": True,
}


class PatientReportFixtures(PublicationFixtures):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.setup_publication()
        outbox = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(self.settings(PORTAL_DEV_OTP_OUTBOX=str(outbox)))
        set_module_enabled(self.facility, "portal", True)
        self.consent = self.grant(self.patient)
        self.portal = self.sign_in()

    def grant(self, patient):
        return Consent.objects.create(patient=patient, kind=Consent.Kind.PORTAL_LINK,
                                     text_version=settings.PORTAL_PRIVACY_NOTICE_VERSION, granted_at=timezone.now())

    def sign_in(self, phone="9800000001"):
        client = APIClient(HTTP_HOST="localhost", REMOTE_ADDR="127.0.0.1")
        challenge = client.post(PORTAL + "login/", {"phone": phone}, format="json")
        self.assertEqual(challenge.status_code, 202, challenge.data)
        reply = client.post(PORTAL + "otp/verify/", {
            "challenge_id": challenge.data["challenge_id"], "purpose": "login", "code": retrieve_local_code(phone),
        }, format="json")
        self.assertEqual(reply.status_code, 200, reply.data)
        client.credentials(HTTP_AUTHORIZATION="Bearer " + reply.data["access"])
        return client

    def cleared(self, value="1.10"):
        _, version = self.ready_report(value)
        self.lifecycle("issue", version)
        self.lifecycle("disclose-to-portal", version, 1)
        return version

    def route(self, version):
        return f"{REPORTS}{version['id']}/"

    def report_access(self, path=REPORTS, expected=200, *, client=None, **kwargs):
        response = (client or self.portal).get(path, **kwargs)
        self.assertEqual(response.status_code, expected, getattr(response, "data", ""))
        self.assertEqual(response["Cache-Control"], "private, no-store")
        return response


@override_settings(**PORTAL_SETTINGS)
class PatientReportTests(PatientReportFixtures, TestCase):
    def test_otp_owner_list_detail_private_pdf_and_audit(self):
        version = self.cleared()
        row = self.report_access().data["results"][0]
        self.assertEqual(str(row["id"]), version["id"])
        self.assertTrue(row["synthetic"])
        self.assertNotIn("tests", row)
        detail = self.report_access(self.route(version)).data
        self.assertEqual(detail["tests"][0]["observations"][0]["value"], "1.10")
        self.assertNotIn("artifact", detail)
        pdf = self.report_access(self.route(version) + "pdf/")
        self.assertEqual(pdf["Content-Type"], "application/pdf")
        self.assertTrue(pdf.content.startswith(b"%PDF-"))
        events = SecurityAuditEvent.objects.filter(action__startswith="portal.lab_report.")
        self.assertEqual(set(events.values_list("action", flat=True)), {
            "portal.lab_report.list_viewed", "portal.lab_report.viewed", "portal.lab_report.pdf_accessed",
        })
        self.assertNotIn("1.10", str(list(events.values_list("metadata", flat=True))))

    def test_cross_patient_facility_and_staff_denials_share_safe_errors(self):
        version = self.cleared()
        self.grant(synthetic_patient(self.facility, 2))
        other = self.sign_in("9800000002")
        hidden = self.report_access(self.route(version), 404, client=other).data
        self.assertEqual(hidden, self.report_access(self.route({"id": uuid4()}), 404, client=other).data)
        self.report_access(self.route(version) + "pdf/", 404, client=other)
        self.assertEqual(self.report_access(client=other, data={"q": self.report_access().data["results"][0]["accession"]})
                         .data["count"], 0)
        self.report_access(expected=403, HTTP_X_FACILITY_CODE="Z01")
        administrator = staff(self.facility, "Hospital administrator", "portal-report-super", clinical=True, superuser=True)
        self.report_access(expected=401, client=client_for(administrator), HTTP_HOST="localhost")
        events = SecurityAuditEvent.objects.filter(action="portal.lab_report.access_denied")
        self.assertEqual(events.count(), 5)
        self.assertFalse(events.exclude(resource_id="").exists())

    def test_pending_clearance_and_unpermitted_search_fields_do_not_leak(self):
        _, version = self.ready_report()
        self.lifecycle("issue", version)
        empty = self.report_access().data
        self.assertEqual((empty["count"], empty["categories"]), (0, []))
        self.report_access(self.route(version), 404)
        self.report_access(self.route(version) + "pdf/", 404)
        self.lifecycle("disclose-to-portal", version, 1)
        self.assertEqual(self.report_access(data={"q": "1.10"}).data["count"], 0)
        self.report_access(data={"patient_id": str(self.patient.pk)}, expected=400)
        self.report_access(data={"issued_from": "2026-02-01", "issued_through": "2026-01-01"}, expected=400)

    def test_filters_and_pagination_operate_after_ownership_and_clearance(self):
        first = self.cleared()
        self.another_order()
        second = self.cleared()
        with patch("apps.portal.lab_report_views.PortalReportPagination.page_size", 1):
            page_one = self.report_access().data
            page_two = self.report_access(data={"page": 2}).data
        self.assertEqual(page_one["count"], 2)
        self.assertIsNotNone(page_one["next"])
        self.assertIsNotNone(page_two["previous"])
        self.assertEqual([str(page["results"][0]["id"]) for page in (page_one, page_two)], [second["id"], first["id"]])
        row = page_one["results"][0]
        date = timezone.localdate().isoformat()
        filtered = self.report_access(data={"q": row["report_number"], "category": row["categories"][0],
                                           "issued_from": date, "issued_through": date}).data
        self.assertEqual(filtered["count"], 1)
        self.assertEqual(filtered["categories"], page_one["categories"])
        self.assertEqual(self.report_access(data={"category": "unknown"}).data["count"], 0)

    def test_withdrawal_revokes_access_and_preserves_bytes_and_history(self):
        version = self.cleared()
        confirmation = self.lifecycle("withdraw/preview", version, 2)["confirmation"]
        self.lifecycle("withdraw", version, 2, confirmation=confirmation, confirmed=True)
        self.assertEqual(self.report_access().data["count"], 0)
        self.report_access(self.route(version), 404)
        self.report_access(self.route(version) + "pdf/", 404)
        self.assertEqual(self.history(version)["count"], 3)
        self.assertEqual(len(list(self.storage.glob("*.pdf"))), 1)

    def test_invalidation_and_replacement_require_fresh_exact_version_clearance(self):
        original = self.cleared()
        self.action("invalidate", 3, reason="synthetic_invalidation")
        self.report_access(self.route(original), 404)
        self.report_access(self.route(original) + "pdf/", 404)
        self.accept_replacement()
        _, replacement = self.ready_report("1.12")
        self.lifecycle("amendments", replacement, 3)
        self.lifecycle("issue", replacement, 4)
        self.assertEqual(self.report_access().data["count"], 0)
        self.report_access(self.route(replacement), 404)
        self.lifecycle("disclose-to-portal", replacement, 5)
        self.assertEqual(self.report_access().data["count"], 1)
        self.report_access(self.route(replacement))
        self.report_access(self.route(original) + "pdf/", 404)

    def test_expired_session_account_suspension_and_consent_withdrawal(self):
        version = self.cleared()
        access = AccessToken(self.portal._credentials["HTTP_AUTHORIZATION"].split()[1])
        access.set_exp(from_time=timezone.now() - timedelta(hours=1))
        expired = APIClient(HTTP_HOST="localhost")
        expired.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
        self.report_access(expected=401, client=expired)
        account = self.patient.portal_account
        account.is_active = False
        account.save(update_fields=["is_active"])
        self.report_access(self.route(version), 401)
        account.is_active = True
        account.save(update_fields=["is_active"])
        self.consent.withdraw()
        self.report_access(self.route(version) + "pdf/", 401)

    def test_artifact_tampering_denies_detail_and_pdf_without_leaking_cause(self):
        version = self.cleared()
        artifact = LabReportArtifact.objects.get()
        file = self.storage / f"{artifact.pk.hex}.pdf"
        data = file.read_bytes()
        file.write_bytes(bytes([data[0] ^ 1]) + data[1:])
        unknown = self.report_access(self.route({"id": uuid4()}), 404).data
        self.assertEqual(self.report_access(self.route(version), 404).data, unknown)
        self.assertEqual(self.report_access(self.route(version) + "pdf/", 404).data, unknown)

    def test_synthetic_opt_in_and_module_requirements_fail_closed(self):
        self.assertTrue(self.portal.get(PORTAL + "capabilities/").data["lab_reports_available"])
        with self.settings(PORTAL_SYNTHETIC_LAB_REPORTS_ENABLED=False):
            self.assertFalse(self.portal.get(PORTAL + "capabilities/").data["lab_reports_available"])
            self.report_access(expected=503)
        set_module_enabled(self.facility, "laboratory", False)
        self.assertFalse(self.portal.get(PORTAL + "capabilities/").data["lab_reports_available"])
        self.report_access(expected=403)


@override_settings(**PORTAL_SETTINGS)
class PatientReportConcurrencyTests(PatientReportFixtures, TransactionTestCase):
    def test_withdrawal_and_pdf_authorization_linearize(self):
        version = self.cleared()
        confirmation = self.lifecycle("withdraw/preview", version, 2)["confirmation"]
        barrier = Barrier(2, timeout=15)

        def pdf():
            close_old_connections()
            try:
                barrier.wait()
                return self.portal.get(self.route(version) + "pdf/").status_code
            finally:
                connections.close_all()

        def withdraw():
            close_old_connections()
            try:
                barrier.wait()
                return self.send_lifecycle("withdraw", version, 2, confirmation=confirmation,
                                           confirmed=True).status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as executor:
            reader = executor.submit(pdf)
            writer = executor.submit(withdraw)
            self.assertIn(reader.result(timeout=25), (200, 404))
            self.assertEqual(writer.result(timeout=25), 200)
        self.report_access(self.route(version) + "pdf/", 404)
