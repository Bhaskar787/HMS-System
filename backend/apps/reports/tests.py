from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from django.apps import apps
from django.db import connection, transaction
from django.test import TestCase
from django.utils import timezone

from apps.billing.tests_base import BillingBase, D
from apps.core.errors import AppendOnlyError
from apps.core.models import Facility
from apps.core.modules import ensure_facility_modules, set_module_enabled
from apps.core.tenants import onboard_tenant
from apps.emr.models import Encounter
from apps.icu.models import IcuUnit
from apps.laboratory.critical_models import LabCriticalNotification
from apps.laboratory.models import LabTest, LabTestVersion
from apps.laboratory.order_models import LabOrder, LabOrderedTest
from apps.laboratory.result_models import LabObservation, LabResultSet
from apps.ot.models import Operation
from apps.ot.services import save_charge_rule as save_ot_charge_rule, save_setup as save_ot_setup
from apps.portal.models import SyntheticPortalProvenance
from apps.reports import urls
from apps.reports.models import Dhis2FacilityConfig, HmisExport, HmisIndicatorMapping
from apps.stores.models import InventoryItem, Store, Vendor
from apps.stores.services import receive_grn


class ReportsTests(BillingBase, TestCase):
    def setUp(self):
        super().setUp()
        set_module_enabled(self.facility, "reports", True)
        self.it_admin = self.staff("itadmin", "IT administrator")

    def _opd_encounter(self, number, status=Encounter.Status.OPEN):
        import datetime as dt
        from apps.scheduling.models import Appointment, DoctorSchedule, Slot
        from apps.scheduling.services import weekday_of
        today = timezone.localdate()
        sched, _ = DoctorSchedule.objects.get_or_create(
            facility=self.facility,
            department=self.ward,
            practitioner=self.doctor_profile,
            weekday=weekday_of(today),
            start_time=dt.time(8, 0),
            end_time=dt.time(17, 0),
            defaults={"slot_minutes": 15, "valid_from": today, "session_type": DoctorSchedule.SessionType.APPOINTMENT},
        )
        idx = Slot.objects.filter(practitioner=self.doctor_profile).count()
        start = timezone.make_aware(dt.datetime.combine(today, dt.time(8, 0))) + timedelta(minutes=15 * idx)
        slot = Slot.objects.create(
            facility=self.facility,
            department=self.ward,
            practitioner=self.doctor_profile,
            schedule=sched,
            start_at=start,
            end_at=start + timedelta(minutes=15),
        )
        appt = Appointment.objects.create(
            patient=self.who,
            slot=slot,
            practitioner=self.doctor_profile,
            appointment_date=today,
            status=Appointment.Status.COMPLETED if status == Encounter.Status.COMPLETED else Appointment.Status.IN_CONSULTATION,
        )
        return Encounter.objects.create(
            facility=self.facility,
            department=self.ward,
            patient=self.who,
            practitioner=self.doctor_profile,
            encounter_type=Encounter.Type.OPD,
            appointment=appt,
            number=number,
            bs_year=2083,
            status=status,
            opened_at=timezone.now(),
            closed_at=timezone.now() if status == Encounter.Status.COMPLETED else None,
            created_by=self.doctor,
        )

    def endpoints(self):
        x = uuid4()
        return [
            ("get", "census/", self.nurse, self.it_admin),
            ("get", "collections/", self.cashier, self.it_admin),
            ("get", "unbilled/", self.cashier, self.it_admin),
            ("get", "diagnostics/", self.doctor, self.it_admin),
            ("get", "stock-alerts/", self.storekeeper if hasattr(self, "storekeeper") else self.pharmacist, self.it_admin),
            ("get", "hmis/config/", self.admin, self.it_admin),
            ("put", "hmis/config/", self.admin, self.nurse),
            ("get", "hmis/mappings/", self.admin, self.it_admin),
            ("post", "hmis/mappings/", self.admin, self.nurse),
            ("patch", f"hmis/mappings/{x}/", self.admin, self.nurse),
            ("get", "hmis/exports/", self.admin, self.it_admin),
            ("post", "hmis/exports/", self.admin, self.nurse),
            ("get", f"hmis/exports/{x}/", self.admin, self.it_admin),
            ("get", f"hmis/exports/{x}/download/", self.admin, self.nurse),
            ("get", "custom-builder/catalog/", self.doctor, self.it_admin),
            ("post", "custom-builder/run/", self.doctor, self.it_admin),
            ("get", "custom-builder/templates/", self.doctor, self.it_admin),
            ("post", "custom-builder/templates/", self.doctor, self.it_admin),
            ("get", f"custom-builder/templates/{x}/", self.doctor, self.it_admin),
            ("delete", f"custom-builder/templates/{x}/", self.doctor, self.it_admin),
            ("get", "digests/", self.admin, self.it_admin),
            ("post", "digests/", self.admin, self.nurse),
            ("get", "digests/runs/", self.admin, self.it_admin),
            ("patch", f"digests/{x}/", self.admin, self.nurse),
            ("delete", f"digests/{x}/", self.admin, self.nurse),
            ("post", f"digests/{x}/send-now/", self.admin, self.nurse),
        ]

    def test_every_endpoint_permission_and_module_off(self):
        self.pharmacist = self.staff("pharm1", "Pharmacist")
        rows = self.endpoints()
        views = [
            (route, method)
            for route in urls.urlpatterns
            for method in ("get", "post", "put", "patch", "delete")
            if hasattr(route.callback.view_class, method)
            and method in route.callback.view_class.http_method_names
        ]
        self.assertEqual(len(rows), len(views))
        for method, path, allowed, denied in rows:
            with self.subTest(f"{method} {path}"):
                c_den = getattr(self.client_for(denied), method)(f"/api/v1/reports/{path}", {} if method != "get" else None, format="json")
                self.assertEqual(c_den.status_code, 403)
                c_ok = getattr(self.client_for(allowed), method)(f"/api/v1/reports/{path}", {} if method != "get" else None, format="json")
                self.assertNotIn(c_ok.status_code, (401, 403, 405, 500))

        set_module_enabled(self.facility, "reports", False)
        for method, path, allowed, _ in rows:
            c_off = getattr(self.client_for(allowed), method)(f"/api/v1/reports/{path}", {} if method != "get" else None, format="json")
            self.assertEqual(c_off.status_code, 403)

    def test_operational_census_collections_unbilled_diagnostics_and_stock(self):
        now = timezone.now()
        today = timezone.localdate()

        # 1. Census data: OPD encounter, ER visit, IPD admission & death discharge, OT, ICU
        self._opd_encounter("OP-TEST-1", status=Encounter.Status.COMPLETED)
        adm = self.admit(patient=self.who, bed=self.c)
        IcuUnit.objects.create(facility=self.facility, ward=self.icu, kind=IcuUnit.Kind.ICU, started_at=now - timedelta(days=1), created_by=self.admin)
        adm2 = self.admit(patient=self.patient("Second Inpatient"), bed=self.b)
        self.leave(adm2, kind="death", note="Cardiac arrest", died_at=now)

        ot_rule = save_ot_charge_rule(facility=self.facility, user=self.admin, block_minutes=30)
        theatre = save_ot_setup(facility=self.facility, user=self.admin, kind="theatre", code="OT1", name="Main OT")
        proc = save_ot_setup(facility=self.facility, user=self.admin, kind="procedure", code="APP", name="Appendectomy")
        Operation.objects.create(
            facility=self.facility,
            number="OT-RPT-1",
            patient=self.who,
            admission=adm,
            department=self.ward,
            procedure=proc,
            side="none",
            urgency="elective",
            anaesthesia="local",
            theatre=theatre,
            surgeon=self.doctor_profile,
            starts_at=now + timedelta(hours=1),
            ends_at=now + timedelta(hours=2),
            charge_rule=ot_rule,
            created_by=self.doctor,
        )

        census = self.api(self.admin, "get", "reports/census/")
        self.assertEqual(census["opd_visits"], 1)
        self.assertEqual(census["ipd_admissions"], 2)
        self.assertEqual(census["ipd_discharges"], 1)
        self.assertEqual(census["ipd_deaths"], 1)
        self.assertEqual(census["ipd_current_admitted"], 1)
        self.assertEqual(census["icu_current_patients"], 1)
        self.assertEqual(census["ot_operations"], 1)

        # 2. Collections & shift summary
        shift = self.shift(opening="100")
        outpatient = self.patient("Outpatient Example")
        inv = self.invoice("500", patient=outpatient)
        self.pay(inv, 500)
        from apps.billing import cashdesk
        cashdesk.close_shift(
            facility=self.facility,
            shift_id=shift.pk,
            counted_cash=D("590"),
            variance_reason="Short by 10",
            user=self.cashier,
        )
        coll = self.api(self.cashier, "get", "reports/collections/")
        self.assertEqual(coll["shift_summary"]["closed_count"], 1)
        self.assertEqual(coll["shift_summary"]["total_variance"], "-10.00")
        self.assertEqual(coll["totals"]["payments"], "500.00")

        # 3. Unbilled services audit (old unpriced charge for discharged patient + privacy check)
        unpriced = self.charge(code="NOPRICE", patient=adm2.patient, occurred_at=now - timedelta(hours=36))
        restricted_patient = self.patient("Restricted Unbilled")
        restricted_patient.is_restricted = True
        restricted_patient.save(update_fields=["is_restricted"])
        self.charge(code="XRAY", patient=restricted_patient, occurred_at=now - timedelta(hours=30))

        unbilled = self.api(self.cashier, "get", "reports/unbilled/?older_than_hours=24")
        self.assertEqual(unbilled["summary"]["total_pending"], 1)
        self.assertEqual(unbilled["summary"]["unpriced_count"], 1)
        self.assertEqual(unbilled["summary"]["after_discharge_or_closure_count"], 1)
        self.assertEqual(unbilled["items"][0]["id"], str(unpriced.pk))

        # 4. Diagnostics backlog
        from django.contrib.auth import get_user_model
        from apps.portal.models import PatientAccount
        p_user = get_user_model().objects.create_user(username="rpt-portal-u", password="x")
        p_acc = PatientAccount.objects.create(
            user=p_user, patient=self.who, phone="9800009999", is_verified=True,
            phone_verified_at=now, consent_at=now,
        )
        prov = SyntheticPortalProvenance.objects.create(account=p_acc, phone_digest="rpt-digest-1")
        from apps.laboratory.models import LabCategory
        lab_cat = LabCategory.objects.create(facility=self.facility, code="HEMA", name="Hematology")
        lab_test = LabTest.objects.create(facility=self.facility, code="CBC", kind=LabTest.Kind.SINGLE)
        lab_ver = LabTestVersion.objects.create(
            test=lab_test, number=1, name="Complete Blood Count", category=lab_cat, department=self.ward,
            published_at=now, published_by=self.doctor, effective_from=now,
        )
        order = LabOrder.objects.create(
            patient=self.who,
            synthetic_provenance=prov,
            facility=self.facility,
            requesting_department=self.ward,
            performing_department=self.ward,
            ordering_practitioner=self.doctor_profile,
            placed_by=self.doctor,
            accession=f"LIS-{self.facility.code}-00000001",
            accession_sequence=1,
            requested_at=now,
        )
        LabOrderedTest.objects.create(order=order, test_version=lab_ver, kind=LabOrderedTest.Kind.TEST, position=1)
        diag = self.api(self.doctor, "get", "reports/diagnostics/")
        self.assertEqual(diag["summary"]["pending_lab_count"], 1)
        self.assertEqual(diag["pending_lab"][0]["test_name"], "Complete Blood Count")
        self.assertEqual(diag["summary"]["pending_critical_count"], 0)

        # 5. Stock alerts (expiry buckets + reorder)
        set_module_enabled(self.facility, "stores", True)
        store = Store.objects.create(facility=self.facility, code="MAIN", name="Main Store")
        vendor = Vendor.objects.create(facility=self.facility, code="V1", name="Med Supply")
        item = InventoryItem.objects.create(
            facility=self.facility, sku="PARA-500", name="Paracetamol", conversion_factor=D("1"), reorder_level=D("20")
        )
        receive_grn(
            facility=self.facility,
            store=store,
            vendor=vendor,
            actor=self.admin,
            lines=[
                {"item_id": item.pk, "batch_no": "B-EXP", "qty_received": "2", "unit_cost": "5", "mrp": "8", "expiry_date": (today - timedelta(days=5)).isoformat()},
                {"item_id": item.pk, "batch_no": "B-30", "qty_received": "3", "unit_cost": "5", "mrp": "8", "expiry_date": (today + timedelta(days=15)).isoformat()},
                {"item_id": item.pk, "batch_no": "B-60", "qty_received": "4", "unit_cost": "5", "mrp": "8", "expiry_date": (today + timedelta(days=45)).isoformat()},
                {"item_id": item.pk, "batch_no": "B-90", "qty_received": "5", "unit_cost": "5", "mrp": "8", "expiry_date": (today + timedelta(days=75)).isoformat()},
            ],
        )
        alerts = self.api(self.admin, "get", "reports/stock-alerts/")
        self.assertEqual(alerts["summary"]["expired_count"], 1)
        self.assertEqual(alerts["summary"]["expiring_30_count"], 1)
        self.assertEqual(alerts["summary"]["expiring_60_count"], 1)
        self.assertEqual(alerts["summary"]["expiring_90_count"], 1)
        self.assertEqual(alerts["summary"]["below_reorder_count"], 1)

    def test_hmis_dhis2_export_and_immutability(self):
        today = timezone.localdate()
        # Refuses before facility configures DHIS2 orgUnit
        self.api(
            self.admin,
            "post",
            "reports/hmis/exports/",
            {"period": "208304", "period_start": today.isoformat(), "period_end": today.isoformat()},
            expect=400,
        )
        self.api(
            self.admin,
            "put",
            "reports/hmis/config/",
            {"org_unit_code": "NP-FAC-001", "org_unit_name": "Synthetic Hospital", "data_set_code": "HMIS-10"},
        )
        self.api(
            self.admin,
            "post",
            "reports/hmis/mappings/",
            {"indicator_key": "opd_visits", "data_element_code": "DE_OPD_01", "display_name": "OPD visits"},
            expect=201,
        )
        self._opd_encounter("OP-HMIS-1", status=Encounter.Status.OPEN)
        exp = self.api(
            self.admin,
            "post",
            "reports/hmis/exports/",
            {"period": "208304", "period_start": today.isoformat(), "period_end": today.isoformat()},
            expect=201,
        )
        self.assertTrue(exp["export_number"].startswith("HMIS/"))
        self.assertEqual(exp["payload_json"]["orgUnit"], "NP-FAC-001")
        self.assertEqual(exp["payload_json"]["dataValues"][0]["dataElement"], "DE_OPD_01")
        self.assertEqual(exp["payload_json"]["dataValues"][0]["value"], 1)

        # CSV download
        csv_resp = self.client_for(self.admin).get(f"/api/v1/reports/hmis/exports/{exp['id']}/download/?format=csv")
        self.assertEqual(csv_resp.status_code, 200)
        self.assertIn("DE_OPD_01", csv_resp.content.decode())

        # Immutability (ORM + DB trigger)
        obj = HmisExport.objects.get(pk=exp["id"])
        with self.assertRaises(AppendOnlyError):
            obj.save()
        with self.assertRaises(Exception):
            with transaction.atomic():
                with connection.cursor() as cur:
                    cur.execute("UPDATE reports_hmisexport SET period = 'hacked' WHERE id = %s", [str(obj.pk)])

    def test_cross_facility_and_cross_tenant_isolation(self):
        self.api(
            self.admin,
            "put",
            "reports/hmis/config/",
            {"org_unit_code": "NP-FAC-001", "data_set_code": "HMIS-10"},
        )
        self.api(
            self.admin,
            "post",
            "reports/hmis/mappings/",
            {"indicator_key": "opd_visits", "data_element_code": "DE_1", "display_name": "OPD"},
            expect=201,
        )
        today = timezone.localdate()
        exp = self.api(
            self.admin,
            "post",
            "reports/hmis/exports/",
            {"period": "208304", "period_start": today.isoformat(), "period_end": today.isoformat()},
            expect=201,
        )

        # Second facility in same tenant
        other_fac = Facility.objects.create(tenant=self.tenant, code="F2", group_code="F02", name="Facility Two")
        ensure_facility_modules(other_fac)
        set_module_enabled(other_fac, "reports", True)
        other_admin = self.staff("other-admin-r", "Hospital administrator", other_fac)
        self.assertEqual(self.api(other_admin, "get", "reports/hmis/exports/", facility=other_fac), [])
        self.api(other_admin, "get", f"reports/hmis/exports/{exp['id']}/", facility=other_fac, expect=404)

        # Second tenant + RLS check
        t2, f2 = onboard_tenant(slug="t2-rpt", name="Tenant 2", facility_code="R03", facility_name="T2 Fac")
        ensure_facility_modules(f2)
        set_module_enabled(f2, "reports", True)
        t2_admin = self.staff("t2-admin-r", "Hospital administrator", f2)
        self.assertEqual(self.api(t2_admin, "get", "reports/hmis/exports/", facility=f2), [])

        with connection.cursor() as cur:
            cur.execute("SET LOCAL app.current_tenant_id = %s", [str(t2.pk)])
            self.assertEqual(HmisExport.objects.count(), 0)
            self.assertEqual(Dhis2FacilityConfig.objects.count(), 0)
            self.assertEqual(HmisIndicatorMapping.objects.count(), 0)
        self.assertEqual(len(list(apps.get_app_config("reports").get_models())), 6)

    def test_custom_report_builder_and_email_digests(self):
        from django.core import mail
        from django.core.management import call_command

        catalog = self.api(self.doctor, "get", "reports/custom-builder/catalog/")
        keys = [s["key"] for s in catalog["sources"]]
        self.assertIn("census", keys)
        self.assertIn("unbilled", keys)

        # Save a custom column-ordered template
        tpl = self.api(
            self.admin,
            "post",
            "reports/custom-builder/templates/",
            {
                "name": "Daily Exec Census",
                "data_source": "census",
                "columns": ["value", "metric"],
                "filters": {},
                "sort_by": "metric",
                "sort_dir": "asc",
            },
            expect=201,
        )
        self.assertEqual(tpl["columns"], ["value", "metric"])

        # Run custom builder in JSON mode (exact column order) & invalid column rejected
        preview = self.api(
            self.doctor,
            "post",
            "reports/custom-builder/run/",
            {"data_source": "census", "columns": ["value", "metric"]},
        )
        self.assertEqual([c["key"] for c in preview["columns"]], ["value", "metric"])
        self.assertGreaterEqual(preview["total_rows"], 1)
        self.api(
            self.doctor,
            "post",
            "reports/custom-builder/run/",
            {"data_source": "census", "columns": ["nonexistent"]},
            expect=400,
        )

        # CSV download works cleanly
        c = self.client_for(self.admin)
        csv_resp = c.post(
            "/api/v1/reports/custom-builder/run/?format=csv",
            {"data_source": "census", "columns": ["metric", "value"]},
            format="json",
        )
        self.assertEqual(csv_resp.status_code, 200)
        self.assertIn("Metric,Value", csv_resp.content.decode())

        # Create email digest schedule and trigger send-now + command
        sched = self.api(
            self.admin,
            "post",
            "reports/digests/",
            {
                "name": "Morning CEO Digest",
                "template_id": tpl["id"],
                "frequency": "daily",
                "send_hour_nepal": 7,
                "recipients": ["director@hospital.local", "accounts@hospital.local"],
            },
            expect=201,
        )
        run = self.api(self.admin, "post", f"reports/digests/{sched['id']}/send-now/", {}, expect=200)
        self.assertEqual(run["status"], "sent")
        self.assertEqual(run["recipient_count"], 2)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["director@hospital.local", "accounts@hospital.local"])
        self.assertEqual(len(mail.outbox[0].attachments), 1)

        call_command("send_report_digests", all=True)
        self.assertEqual(len(mail.outbox), 2)
        runs = self.api(self.admin, "get", "reports/digests/runs/")
        self.assertEqual(len(runs), 2)
