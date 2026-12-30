"""Units, flowsheet, GCS, SOFA, fluids, access and isolation."""
from datetime import timedelta
from uuid import uuid4

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from apps.core.errors import AppendOnlyError, ModuleLockedError
from apps.core.models import Facility, SecurityAuditEvent
from apps.core.modules import ensure_facility_modules, is_module_enabled, set_module_enabled
from apps.core.tenants import onboard_tenant
from apps.emr.models import Vitals
from apps.icu import selectors, services
from apps.icu.models import FlowsheetEntry, IcuUnit
from apps.icu.services import IcuConflict, IcuError
from apps.ipd import nursing
from apps.ipd.models import BedStay
from apps.ipd.services import IpdConflict, cancel_admission, transfer
from apps.ipd.tests_base import IpdBase
from apps.ot.tests import assert_hidden
from apps.patients import merge_services

HOUR = timedelta(hours=1)
GCS = {"gcs_eye": 4, "gcs_verbal": 5, "gcs_motor": 6}


class IcuBase(IpdBase):
    def setUp(self):
        super().setUp()
        set_module_enabled(self.facility, "icu", True)
        # Noon today in hospital time, so the hours of these tests stay within one day.
        self.noon = timezone.localtime().replace(hour=12, minute=0, second=0, microsecond=0) - timedelta(days=1)
        self.unit = services.add_unit(
            facility=self.facility, ward_id=self.icu.pk, kind="icu", user=self.admin, now=self.noon - timedelta(days=9))

    def admit_icu(self, patient=None, **changes):
        return self.admit(patient, self.c, now=self.noon, **changes)

    def entry(self, admission, **changes):
        return services.record_entry(**{
            "facility": self.facility, "admission_id": admission.pk, "user": self.nurse, "vitals": {"pulse": 80}, **changes})

    def api(self, *args, **kwargs):
        return self.ipd(*args, api="icu", **kwargs)

    def sheet(self, admission, now=None, day=None):
        now = now or timezone.now()
        return selectors.flowsheet(admission, day or timezone.localdate(self.noon), now)


class AccessTests(IcuBase, TestCase):
    def endpoints(self):
        one, x = f"admissions/{self.admit_icu().pk}/", uuid4()
        return [
            ("get", "setup/", self.admin, self.desk), ("post", "units/", self.admin, self.doctor),
            ("patch", f"units/{x}/", self.admin, self.nurse), ("delete", f"units/{x}/", self.admin, self.nurse),
            ("get", "patients/", self.nurse, self.admin), ("get", one + "flowsheet/", self.doctor, self.desk),
            ("post", one + "entries/", self.nurse, self.desk), ("post", one + "fluids/", self.nurse, self.admin),
            ("post", one + "sofa/", self.doctor, self.cashier),
        ]

    def status(self, user, method, path):
        body = None if method == "get" else {}
        return getattr(self.client_for(user), method)(f"/api/v1/icu/{path}", body, format="json").status_code

    def test_every_endpoint_is_listed_and_needs_its_permission(self):
        from apps.icu.urls import urlpatterns
        rows = self.endpoints()
        views = [(route, method) for route in urlpatterns for method in ("get", "post", "put", "patch", "delete")
                 if hasattr(route.callback.view_class, method)]
        self.assertEqual(len(rows), len(views))
        for method, path, allowed, denied in rows:
            with self.subTest(f"{method} {path}"):
                self.assertEqual(self.status(denied, method, path), 403)
                self.assertNotIn(self.status(allowed, method, path), (401, 403, 405, 500))

    def test_needs_both_modules_and_stays_on_while_patients_are_in_it(self):
        _, facility = onboard_tenant(slug="c-2", name="P2", plan_code="growth", facility_code="C09", facility_name="P2")
        self.assertFalse(is_module_enabled(facility, "icu"))
        rows = self.endpoints()
        with self.assertRaisesRegex(ModuleLockedError, "1 patients"):
            set_module_enabled(self.facility, "icu", False)
        admission = BedStay.objects.get().admission
        self.leave(admission)
        for module in ("icu", "ipd"):
            set_module_enabled(self.facility, "icu", module != "icu")
            set_module_enabled(self.facility, "ipd", module != "ipd")
            for method, path, allowed, _ in rows:
                with self.subTest(f"{module} off: {method} {path}"):
                    self.assertEqual(self.status(allowed, method, path), 403)

    def test_an_icu_patient_blocks_a_merge_and_their_admission_is_not_a_mistake(self):
        patient, on_file = self.patient("Duplicate Example"), self.patient()
        admission = self.admit_icu(patient)
        with transaction.atomic():
            self.assertEqual(merge_services.inspect_pair(patient, on_file, self.facility)[1]["blockers"], ["An open admission exists."])
        services.record_sofa(facility=self.facility, admission_id=admission.pk, user=self.doctor, liver=1)
        with self.assertRaisesRegex(IpdConflict, "already recorded"):
            cancel_admission(facility=self.facility, admission_id=admission.pk, reason="x", user=self.nurse)

    def test_audit_rows_carry_no_patient_data(self):
        admission = self.admit_icu()
        self.entry(admission, note="SECRET")
        self.api(self.nurse, "get", f"admissions/{admission.pk}/flowsheet/")
        rows = SecurityAuditEvent.objects.filter(action__startswith="icu.")
        self.assertGreater(rows.count(), 2)
        for secret in ("SECRET", admission.patient.name, str(admission.patient_id)):
            self.assertNotIn(secret, " ".join(str(row.metadata) for row in rows))


class UnitTests(IcuBase, TestCase):
    def test_a_ward_is_marked_changed_and_released(self):
        self.api(self.admin, "post", "units/", {"ward_id": self.icu.pk, "kind": "hdu"}, expect=409)
        self.api(self.admin, "post", "units/", {"ward_id": uuid4(), "kind": "hdu"}, expect=400)
        self.assertEqual(self.api(self.admin, "patch", f"units/{self.unit.pk}/", {"kind": "hdu"})["kind"], "hdu")
        admission = self.admit_icu()
        self.api(self.admin, "delete", f"units/{self.unit.pk}/", expect=409)
        self.leave(admission)
        self.client_for(self.admin).delete(f"/api/v1/icu/units/{self.unit.pk}/")
        self.assertEqual(self.api(self.admin, "get", "setup/")["units"], [])
        self.assertEqual(len(self.sheet(admission)["periods"]), 1)  # the past chart stays readable

    def test_the_database_refuses_a_ward_marked_twice(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            IcuUnit.objects.create(facility=self.facility, ward=self.icu, kind="icu", started_at=self.noon)

    def test_only_patients_on_a_bed_of_the_unit_are_listed(self):
        self.admit()
        icu = self.admit_icu(self.patient("Second Example"))
        self.entry(icu, ventilator_mode="Synthetic mode", fio2=40, **GCS)
        rows = self.api(self.nurse, "get", "patients/")
        self.assertEqual([row["id"] for row in rows], [str(icu.pk)])
        self.assertEqual((rows[0]["unit_kind"], rows[0]["gcs"]["gcs_total"], rows[0]["ventilation"]["fio2"], rows[0]["sofa"]),
                         ("icu", 15, 40, None))
        transfer(facility=self.facility, admission_id=icu.pk, bed_id=self.b.pk, reason="Better", user=self.nurse)
        self.assertEqual(self.api(self.nurse, "get", "patients/"), [])


class FlowsheetTests(IcuBase, TestCase):
    def test_missing_hours_are_visible(self):
        admission = self.admit(None, self.c, now=self.noon + timedelta(minutes=20))
        for hour in (0.5, 2.25):
            self.entry(admission, at=self.noon + hour * HOUR, now=self.noon + 4 * HOUR)
        rows = self.sheet(admission, now=self.noon + 4.5 * HOUR)["hours"]
        self.assertEqual(len(rows), 24)
        # 12 is partial, 13 and 15 have nothing, 14 is charted, 16 is still running.
        self.assertEqual([row["hour"].hour for row in rows if row["is_missing"]], [13, 15])
        self.assertEqual([row["hour"].hour for row in rows if row["in_unit"]], [12, 13, 14, 15, 16])

    def test_the_ward_before_and_after_the_unit_does_not_count(self):
        admission = self.admit(None, self.a, now=self.noon - 3 * HOUR)
        for bed, hour in ((self.c, 0), (self.b, 2)):
            transfer(facility=self.facility, admission_id=admission.pk, bed_id=bed.pk, reason="x", user=self.nurse, now=self.noon + hour * HOUR)
        rows = self.sheet(admission, now=self.noon + 6 * HOUR)
        self.assertEqual([row["hour"].hour for row in rows["hours"] if row["is_missing"]], [12, 13])
        with self.assertRaisesRegex(IcuError, "not in intensive care at that time"):
            self.entry(admission, at=self.noon - HOUR)
        with self.assertRaisesRegex(IcuError, "not in intensive care at that time"):
            self.entry(admission, at=self.noon + 4 * HOUR)
        self.assertEqual(self.entry(admission, at=self.noon + HOUR).at, self.noon + HOUR)  # charted late

    def test_vitals_are_the_same_as_on_the_ward(self):
        admission = self.admit_icu()
        self.entry(admission, at=self.noon + 0.5 * HOUR, vitals={"pulse": 81})
        nursing.record_vitals(facility=self.facility, admission_id=admission.pk, user=self.nurse,
                              values={"pulse": 90, "taken_at": self.noon + 1.5 * HOUR})
        self.assertEqual(Vitals.objects.count(), 2)
        rows = self.sheet(admission, now=self.noon + 2 * HOUR)["hours"]
        self.assertEqual([[row.pulse for row in rows[hour]["vitals"]] for hour in (12, 13)], [[81], [90]])
        self.assertEqual([row for row in rows if row["is_missing"]], [])

    def test_a_correction_replaces_the_entry_and_its_vitals(self):
        admission = self.admit_icu()
        first = self.entry(admission, at=self.noon + 0.5 * HOUR, **GCS)
        with self.assertRaisesRegex(IcuError, "wrong with"):
            self.entry(admission, corrects_id=first.pk)
        second = self.entry(admission, corrects_id=first.pk, vitals={"pulse": 60}, note="Wrong patient")
        self.assertEqual((second.at, second.vitals.corrects_id), (first.at, first.vitals_id))
        third = self.entry(admission, corrects_id=second.pk, vitals=None, note="GCS was wrong", at=self.noon + 3 * HOUR,
                           **{**GCS, "gcs_eye": 3})
        self.assertEqual((third.vitals_id, third.at, third.gcs_total), (second.vitals_id, first.at, 14))
        with self.assertRaises(IcuConflict):
            self.entry(admission, corrects_id=first.pk, note="x")
        with self.assertRaises(AppendOnlyError):
            FlowsheetEntry.objects.update(note="x")
        # The ward corrected the same vitals meanwhile: the correction goes on top of theirs.
        nursing.record_vitals(facility=self.facility, admission_id=admission.pk, user=self.nurse,
                              values={"pulse": 61, "corrects": second.vitals_id, "taken_at": first.at})
        fourth = self.entry(admission, corrects_id=third.pk, vitals={"pulse": 62}, note="x")
        self.assertEqual([row.pulse for row in Vitals.objects.filter(corrections__isnull=True)], [fourth.vitals.pulse])
        self.leave(admission)
        self.assertEqual(self.entry(admission, corrects_id=fourth.pk, vitals=None, note="After leaving").note, "After leaving")
        with self.assertRaisesRegex(IcuConflict, "closed"):
            self.entry(admission)

    def test_what_an_entry_must_hold(self):
        path = f"admissions/{self.admit_icu().pk}/entries/"
        for body in ({}, {"vitals": {}}, {"fio2": 40}, {"ventilator_mode": "x", "fio2": 20}, {"vitals": {"pulse": 900}},
                     {"vitals": {"bp_systolic": 120}}, {"gcs_eye": 4}, {"gcs_eye": 4, "gcs_motor": 6},
                     {**GCS, "verbal_not_testable": True}, {**GCS, "gcs_motor": 7}, {"note": "x", "at": timezone.now() + HOUR}):
            with self.subTest(body):
                self.api(self.nurse, "post", path, body, expect=400)
        self.assertFalse(FlowsheetEntry.objects.exists() or Vitals.objects.exists())
        self.assertEqual(self.api(self.nurse, "post", path, GCS, expect=201)["gcs_total"], 15)
        tube = self.api(self.nurse, "post", path, {"gcs_eye": 3, "gcs_motor": 5, "verbal_not_testable": True}, expect=201)
        self.assertIsNone(tube["gcs_total"])  # no total is made up for a part that was not tested

    def test_fluids_are_the_wards_own_and_add_up_by_hour_and_day(self):
        admission = self.admit_icu()
        path = f"admissions/{admission.pk}/"
        for direction, kind, volume, hour in (("in", "iv", 100, 0.5), ("in", "oral", 50, 0.7), ("out", "urine", 60, 1.5)):
            self.api(self.nurse, "post", path + "fluids/", {
                "direction": direction, "kind": kind, "volume_ml": volume, "at": self.noon + hour * HOUR}, expect=201)
        wrong = admission.fluids.get(volume_ml=50)
        self.api(self.nurse, "post", path + "fluids/", {
            "direction": "in", "kind": "oral", "note": "Not given", "corrects_id": wrong.pk}, expect=201)
        data = self.api(self.nurse, "get", path + f"flowsheet/?date={timezone.localdate(self.noon)}")
        self.assertEqual([(row["intake"], row["output"]) for row in data["hours"][12:14]], [(100, 0), (0, 60)])
        self.assertEqual((data["day_total"], len(data["fluids"])), ({"intake": 100, "output": 60, "balance": 40}, 4))
        self.assertEqual(self.ward_api(self.nurse, "get", path + "fluids/")["whole_stay"]["balance"], 40)

    def test_sofa_is_what_staff_chose_and_a_partial_score_has_no_total(self):
        path = f"admissions/{self.admit_icu().pk}/sofa/"
        parts = {"respiration": 2, "coagulation": 0, "liver": 1, "cardiovascular": 3, "nervous_system": 1}
        self.api(self.doctor, "post", path, {}, expect=400)
        self.api(self.doctor, "post", path, {"liver": 5}, expect=400)
        partial = self.api(self.doctor, "post", path, parts, expect=201)
        self.assertIsNone(partial["total"])
        self.api(self.doctor, "post", path, {**parts, "kidney": 4, "corrects_id": partial["id"]}, expect=400)
        full = self.api(self.doctor, "post", path, {**parts, "kidney": 4, "corrects_id": partial["id"], "note": "Result came"}, expect=201)
        self.assertEqual(full["total"], 11)
        self.assertEqual(self.api(self.nurse, "get", "patients/")[0]["sofa"]["total"], 11)

    def test_a_patient_who_never_was_in_the_unit_has_no_flowsheet(self):
        admission = self.admit()
        self.api(self.nurse, "get", f"admissions/{admission.pk}/flowsheet/", expect=404)
        with self.assertRaises(IcuError):
            self.entry(admission)


class IsolationTests(IcuBase, TestCase):
    def assert_isolated(self, facility):
        admission = self.admit_icu()
        nurse, admin = self.staff("nur", "Nurse", facility), self.staff("adm", "Hospital administrator", facility)
        self.assertEqual(self.api(nurse, "get", "patients/", facility=facility), [])
        self.assertEqual(self.api(admin, "get", "setup/", facility=facility), {"units": [], "wards": []})
        self.api(admin, "post", "units/", {"ward_id": self.med.pk, "kind": "icu"}, expect=400, facility=facility)
        one = f"admissions/{admission.pk}/"
        for user, method, path, body in (
                (nurse, "get", one + "flowsheet/", None), (nurse, "post", one + "entries/", {"note": "x"}),
                (nurse, "post", one + "fluids/", {"direction": "in", "kind": "oral", "volume_ml": 5}),
                (nurse, "post", one + "sofa/", {"liver": 1}), (admin, "patch", f"units/{self.unit.pk}/", {"kind": "hdu"}),
                (admin, "delete", f"units/{self.unit.pk}/", None)):
            with self.subTest(f"{method} {path}"):
                self.api(user, method, path, body, expect=404, facility=facility)

    def test_other_facility_of_the_same_group(self):
        facility = Facility.objects.create(code="E05", name="Branch", group_code="E05", tenant=self.tenant)
        ensure_facility_modules(facility)
        for module in ("ipd", "icu"):
            set_module_enabled(facility, module, True)
        self.assert_isolated(facility)

    def test_other_tenant(self):
        _, facility = onboard_tenant(slug="er-b", name="ER B", plan_code="growth", facility_code="E02", facility_name="ER B")
        for module in ("ipd", "icu"):
            set_module_enabled(facility, module, True)
        self.assert_isolated(facility)

    def test_manager_and_database_policy_hide_every_table_from_other_tenants(self):
        admission = self.admit_icu()
        self.entry(admission)
        services.record_sofa(facility=self.facility, admission_id=admission.pk, user=self.doctor, liver=1)
        other, _ = onboard_tenant(slug="er-b", name="ER B", plan_code="growth", facility_code="E02", facility_name="ER B")
        assert_hidden(self, "icu", 3, other)
