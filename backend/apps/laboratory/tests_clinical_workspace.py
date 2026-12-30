"""Synthetic encounter-linked ordering and treating-doctor report boundaries."""
from datetime import time
from uuid import uuid4

from django.test import TestCase, override_settings
from django.utils import timezone

from apps.core.modules import set_module_enabled
from apps.emr.models import Encounter
from apps.identity.models import PractitionerProfile
from apps.queue.models import WalkInTicket
from apps.scheduling.models import DoctorSchedule
from apps.core.models import SecurityAuditEvent

from .models import LabOrder
from .tests import client_for, staff
from .tests_orders import OrderFixtures, ORDER_SETTINGS, ORDERS, scoped_post
from .tests_publication import PublicationFixtures


def encounter_for(facility, department, practitioner, patient):
    now = timezone.now()
    schedule = DoctorSchedule.objects.create(
        facility=facility, department=department, practitioner=practitioner, weekday=0,
        start_time=time(9), end_time=time(12), valid_from=timezone.localdate(),
        session_type="walk_in",
    )
    ticket = WalkInTicket.objects.create(
        facility=facility, department=department, practitioner=practitioner, patient=patient,
        schedule=schedule, session_date=timezone.localdate(), session_start_at=now,
        session_end_at=now + timezone.timedelta(hours=1), token_number=1, status="waiting",
        approx_time=now, fee_npr=0, public_code=uuid4().hex[:24],
    )
    return Encounter.objects.create(
        facility=facility, department=department, practitioner=practitioner, patient=patient,
        walk_in_ticket=ticket, number="OP-2083-0000001", bs_year=2083, opened_at=now,
    )


@override_settings(**ORDER_SETTINGS)
class ClinicalOrderTests(OrderFixtures, TestCase):
    def setUp(self):
        self.setup_lab()
        set_module_enabled(self.facility, "emr", True)
        self.practitioner = PractitionerProfile.objects.get(staff__user=self.doctor)
        self.encounter = encounter_for(self.facility, self.clinic, self.practitioner, self.patient)

    def test_linked_order_preserves_distinct_performing_department_and_replay(self):
        key = str(uuid4())
        payload = {**self.payload(), "encounter_id": self.encounter.pk}
        result = self.submit(payload, key=key)
        self.assertEqual(result["encounter"], self.encounter.pk)
        row = LabOrder.objects.get(pk=result["id"])
        self.assertEqual(row.requesting_department, self.clinic)
        self.assertEqual(row.performing_department, self.lab)
        self.assertEqual(self.submit(payload, key=key, expected=200)["id"], result["id"])

    def test_other_doctor_completed_encounter_and_wrong_patient_denied(self):
        other = staff(self.facility, "Doctor", "other-clinician", clinical=True)
        payload = {**self.payload(), "encounter_id": self.encounter.pk}
        self.submit(payload, doctor=other, expected=403)
        self.encounter.status = Encounter.Status.COMPLETED
        self.encounter.save(update_fields=["status"])
        self.submit(payload, expected=403)
        self.assertFalse(LabOrder.objects.exists())

    def test_catalogue_includes_performing_department_for_treating_doctor(self):
        url = f"/api/v1/laboratory/orders/encounters/{self.encounter.pk}/catalogue/"
        response = client_for(self.doctor).get(url, HTTP_HOST="localhost", HTTP_X_DEPARTMENT_CODE="CLINIC")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertIn(self.test["id"], [row["id"] for row in response.data["results"]])
        other = staff(self.facility, "Doctor", "other-cat-doc", clinical=True)
        response = client_for(other).get(url, HTTP_HOST="localhost", HTTP_X_DEPARTMENT_CODE="CLINIC")
        self.assertEqual(response.status_code, 404)

    def test_unresolved_order_blocks_department_deactivation(self):
        from apps.identity.lifecycle_services import _department_details
        self.submit({**self.payload(), "encounter_id": self.encounter.pk})
        self.assertTrue(_department_details(self.clinic, "deactivate")["rows"]["unresolved_laboratory_orders"])
        self.assertTrue(_department_details(self.lab, "deactivate")["blockers"])


@override_settings(**ORDER_SETTINGS)
class ClinicalReportTests(PublicationFixtures, TestCase):
    def test_issued_only_for_active_treating_doctor(self):
        self.setup_publication(critical=True)
        result, version = self.ready_report("1.20")
        self.acknowledge_critical(result)
        self.lifecycle("issue", version)
        practitioner = PractitionerProfile.objects.get(staff__user=self.doctor)
        set_module_enabled(self.facility, "emr", True)
        encounter = encounter_for(self.facility, self.clinic, practitioner, self.patient)
        url = f"/api/v1/laboratory/orders/encounters/{encounter.pk}/reports/"
        client = client_for(self.doctor)
        def get(client):
            return client.get(url, HTTP_HOST="localhost", HTTP_X_DEPARTMENT_CODE="CLINIC")
        response = get(client)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["count"], 1)
        self.assertTrue(SecurityAuditEvent.objects.filter(action="laboratory.report.clinical_viewed").exists())
        other = staff(self.facility, "Doctor", "unrelated-clinician", clinical=True)
        self.assertEqual(get(client_for(other)).status_code, 404)
        encounter.status = Encounter.Status.COMPLETED
        encounter.save(update_fields=["status"])
        self.assertEqual(get(client).status_code, 404)

    def test_private_pdf_rechecks_withdrawal(self):
        self.setup_publication(critical=True)
        result, version = self.ready_report("1.20")
        self.acknowledge_critical(result)
        self.lifecycle("issue", version)
        set_module_enabled(self.facility, "emr", True)
        practitioner = PractitionerProfile.objects.get(staff__user=self.doctor)
        encounter = encounter_for(self.facility, self.clinic, practitioner, self.patient)
        url = f"/api/v1/laboratory/orders/encounters/{encounter.pk}/reports/{version['id']}/pdf/"
        client = client_for(self.doctor)
        response = client.get(url, HTTP_HOST="localhost", HTTP_X_DEPARTMENT_CODE="CLINIC")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        token = self.lifecycle("withdraw/preview", version, 1)["confirmation"]
        self.lifecycle("withdraw", version, 1, confirmed=True, confirmation=token)
        self.assertEqual(client.get(url, HTTP_HOST="localhost", HTTP_X_DEPARTMENT_CODE="CLINIC").status_code, 404)


from .tests_portal_reports import PatientReportFixtures, PORTAL_SETTINGS


@override_settings(**PORTAL_SETTINGS)
class LinkedClinicalWorkflowTests(PatientReportFixtures, TestCase):
    def submit(self, payload=None, **kwargs):
        if not hasattr(self, "encounter"):
            set_module_enabled(self.facility, "emr", True)
            practitioner = PractitionerProfile.objects.get(staff__user=self.doctor)
            self.encounter = encounter_for(self.facility, self.clinic, practitioner, self.patient)
        return super().submit({**(payload or self.payload()), "encounter_id": self.encounter.pk}, **kwargs)

    def test_linked_order_to_independent_release_and_portal(self):
        result, version = self.ready_report("1.20")
        self.assertEqual(LabOrder.objects.get(pk=self.order["id"]).encounter_id, self.encounter.pk)
        self.acknowledge_critical(result)
        self.lifecycle("issue", version)
        self.lifecycle("disclose-to-portal", version, 1)
        url = f"/api/v1/laboratory/orders/encounters/{self.encounter.pk}/reports/"
        response = client_for(self.doctor).get(url, HTTP_HOST="localhost", HTTP_X_DEPARTMENT_CODE="CLINIC")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["results"][0]["id"], version["id"])
        self.report_access(self.route(version))


from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import patch
from django.db import close_old_connections, connections, transaction
from django.test import TransactionTestCase


@override_settings(**ORDER_SETTINGS)
class ClinicalOrderConcurrencyTests(OrderFixtures, TransactionTestCase):
    def test_completion_winning_encounter_lock_rejects_order(self):
        from apps.emr import authorization
        self.setup_lab()
        set_module_enabled(self.facility, "emr", True)
        practitioner = PractitionerProfile.objects.get(staff__user=self.doctor)
        encounter = encounter_for(self.facility, self.clinic, practitioner, self.patient)
        reached = Event()
        original = authorization.clinical_encounters

        def signal(*args, **kwargs):
            result = original(*args, **kwargs)
            reached.set()
            return result

        def submit():
            close_old_connections()
            try:
                return scoped_post(client_for(self.doctor), ORDERS, {
                    **self.payload(), "encounter_id": encounter.pk,
                }, department="CLINIC").status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=1) as pool, patch.object(authorization, "clinical_encounters", signal):
            with transaction.atomic():
                locked = Encounter.objects.select_for_update().get(pk=encounter.pk)
                pending = pool.submit(submit)
                self.assertTrue(reached.wait(10))
                locked.status = Encounter.Status.COMPLETED
                locked.save(update_fields=["status"])
            self.assertEqual(pending.result(timeout=15), 403)
        self.assertFalse(LabOrder.objects.exists())
