from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.test import TestCase

from apps.core.tenant_context import tenant_context
from apps.core.tenants import onboard_tenant
from apps.patients.services import register_patient

from .models import PendingCharge
from .services import cancel_charge, capture_charge, mark_billed


class ChargeCaptureTests(TestCase):
    def setUp(self):
        self.tenant, self.facility = onboard_tenant(
            slug="chg-a", name="A", plan_code="enterprise", facility_code="C01", facility_name="A")
        self.other_tenant, self.other_facility = onboard_tenant(
            slug="chg-b", name="B", plan_code="enterprise", facility_code="C02", facility_name="B")
        self.patient = self.make_patient(self.facility)

    def make_patient(self, facility):
        return register_patient(
            facility=facility, data={"name": "Test Example Rai", "sex": "F", "dob": date(1990, 1, 1)}, registered_by=None)

    def capture(self, **changes):
        data = dict(
            facility=self.facility, patient=self.patient, source_module="pharmacy", source_type="dispense_line",
            source_id="1", service_code="DRUG", description="Paracetamol", quantity="10", unit_price="1.50")
        return capture_charge(**{**data, **changes})

    def test_registration_sets_the_tenant(self):
        self.assertEqual(self.patient.tenant_id, self.tenant.pk)

    def test_retry_returns_the_same_charge_and_a_changed_retry_is_refused(self):
        row = self.capture()
        self.assertEqual(self.capture().pk, row.pk)
        for change in ({"quantity": "11"}, {"unit_price": None}, {"service_code": "OTHER"}):
            with self.assertRaises(ValidationError):
                self.capture(**change)
        self.assertNotEqual(self.capture(charge_key="service_fee").pk, row.pk)
        self.assertEqual(PendingCharge.objects.count(), 2)

    def test_invalid_amounts_and_cross_tenant_patient_are_refused(self):
        for change in ({"quantity": "0"}, {"unit_price": "-1"}, {"patient": self.make_patient(self.other_facility)}):
            with self.assertRaises(ValidationError):
                self.capture(**change)
        self.assertEqual(PendingCharge.objects.count(), 0)

    def test_a_charge_is_settled_only_once(self):
        billed = mark_billed(facility=self.facility, charge_id=self.capture().pk, reference="INV-1")
        self.assertEqual((billed.status, billed.billed_reference), ("billed", "INV-1"))
        with self.assertRaises(ValidationError):
            mark_billed(facility=self.facility, charge_id=billed.pk, reference="INV-2")
        with self.assertRaises(ValidationError):
            cancel_charge(facility=self.facility, charge_id=billed.pk, reason="late", actor=None)
        pending = self.capture(source_id="2")
        with self.assertRaises(ValidationError):
            cancel_charge(facility=self.facility, charge_id=pending.pk, reason=" ", actor=None)
        cancelled = cancel_charge(facility=self.facility, charge_id=pending.pk, reason="Wrong item", actor=None)
        self.assertEqual((cancelled.status, cancelled.unit_price), ("cancelled", Decimal("1.50")))

    def test_other_tenant_and_facility_cannot_see_or_settle(self):
        row = self.capture()
        with self.assertRaises(PendingCharge.DoesNotExist):
            mark_billed(facility=self.other_facility, charge_id=row.pk, reference="INV-1")
        with tenant_context(self.other_tenant):
            self.assertEqual(PendingCharge.objects.count(), 0)

    def test_database_policy_hides_other_tenants(self):
        self.capture()
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(
                "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'hms_rls_verify') "
                "THEN CREATE ROLE hms_rls_verify NOLOGIN NOSUPERUSER NOBYPASSRLS; END IF; END $$;")
            cursor.execute("GRANT USAGE ON SCHEMA public TO hms_rls_verify")
            cursor.execute("GRANT SELECT ON charges_pendingcharge TO hms_rls_verify")
            cursor.execute("SET LOCAL ROLE hms_rls_verify")
            for tenant, expected in ((self.tenant, 1), (self.other_tenant, 0)):
                cursor.execute("SELECT set_config('app.current_tenant_id', %s, true)", [str(tenant.pk)])
                cursor.execute("SELECT count(*) FROM charges_pendingcharge")
                self.assertEqual(cursor.fetchone()[0], expected)
            cursor.execute("RESET ROLE")
            cursor.execute("SELECT set_config('app.current_tenant_id', '', true)")
