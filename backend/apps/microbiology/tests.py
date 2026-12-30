"""Culture and histopathology on the laboratory's own lifecycle, with synthetic organisms and drugs."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

from django.db import IntegrityError, close_old_connections, connections, transaction
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from apps.core.errors import AppendOnlyError, ModuleLockedError
from apps.core.models import FacilityModule, SecurityAuditEvent
from apps.core.modules import set_module_enabled
from apps.core.tenants import onboard_tenant
from apps.identity.models import PractitionerProfile
from apps.laboratory import report_pdf
from apps.laboratory.models import LabReportResult, LabResultSet
from apps.laboratory.tests import client_for, staff
from apps.laboratory.tests_clinical_workspace import encounter_for
from apps.laboratory.tests_orders import CATALOGUE, ORDER_SETTINGS
from apps.laboratory.tests_portal_reports import PORTAL_SETTINGS, PatientReportFixtures
from apps.laboratory.tests_publication import PublicationFixtures
from apps.patients.merge_services import inspect_pair

from . import selectors, services
from .models import CultureFinding, HistologyFinding, Isolate, Organism

API = "/api/v1/microbiology/"
NO_GROWTH = {"stage": "final", "growth": "no_growth"}


class MicroFixtures(PublicationFixtures):
    specialty = "culture"

    def setup_micro(self):
        self.setup_publication(critical=False)
        set_module_enabled(self.facility, "microbiology", True)
        self.second_pathologist = staff(self.facility, "Pathologist", "second-pathologist", clinical=True)
        self.organisms = [self.entry("organisms", f"ORG{n}", f"Synthetic organism {n}") for n in (1, 2)]
        self.drugs = [self.entry("antibiotics", f"DRUG{n}", f"Synthetic drug {n}") for n in (1, 2)]
        self.version_id = self.specialist_test("SPECIAL", self.specialty)
        self.new_order()

    def entry(self, kind, code, name, **kwargs):
        return self.micro("post", f"{kind}/", {"code": code, "name": name}, actor=self.manager, expected=201, **kwargs)["id"]

    def specialist_draft(self):
        return {"name": f"Synthetic {self.specialty}", "category_id": self.category_id, "department_id": self.lab.pk,
                "method": "SYNTH", "parameters": [],
                "specimen_requirements": [{"code": "MOCK", "specimen_type": "SIM", "container_type": "SIM_VIAL"}]}

    def create_test(self, code, specialty, *, kind="single", draft=None):
        return self.manage.post(CATALOGUE + "tests/", {
            "code": code, "kind": kind, "specialty": specialty, "draft": draft or self.specialist_draft(),
        }, format="json", HTTP_HOST="localhost")

    def specialist_test(self, code, specialty):
        created = self.create_test(code, specialty)
        self.assertEqual(created.status_code, 201, created.data)
        published = self.approve.post(CATALOGUE + f"versions/{created.data['id']}/publish/", {
            "expected_revision": 1, "effective_from": timezone.localdate()}, format="json", HTTP_HOST="localhost")
        self.assertEqual(published.status_code, 200, published.data)
        return published.data["id"]

    def new_order(self):
        self.order = self.submit(self.payload(versions=[{"id": self.version_id}]))
        slots = self.task_slots(self.order)
        self.item_id = slots[0]["ordered_test_id"]
        self.sample = self.collect(payload=self.collection_payload(slots[:1]))["specimen"]
        self.accept()

    def micro(self, method, path, data=None, *, actor=None, expected=200, department="LAB"):
        client = client_for(actor or self.technologist)
        extra = {"HTTP_HOST": "localhost", "HTTP_X_DEPARTMENT_CODE": department}
        response = (client.get(API + path, data, **extra) if method == "get"
                    else getattr(client, method)(API + path, data, format="json", **extra))
        self.assertEqual(response.status_code, expected, getattr(response, "data", response))
        return response.data

    def item(self):
        return self.call("get", f"items/{self.item_id}/")

    def detail_page(self, **kwargs):
        return self.micro("get", f"items/{self.item_id}/", **kwargs)

    def start(self, *, expected=201):
        current = self.item()
        if not current["assigned_to_id"]:
            current = self.call("post", f"items/{self.item_id}/claim/", {"expected_revision": current["work_revision"]})
        data = self.micro("post", f"items/{self.item_id}/results/", {"expected_revision": current["work_revision"]},
                          expected=expected)
        return data["results"][0] if expected == 201 else data

    def growth(self, *organisms, results=("S", "R"), stage="final", **extra):
        return {"stage": stage, "growth": "growth", "isolates": [
            {"organism_id": organism, "quantity": "Heavy", "susceptibilities": [
                {"antibiotic_id": drug, "result": result} for drug, result in zip(self.drugs, results)]}
            for organism in organisms or self.organisms[:1]], **extra}

    def save(self, result, data, *, kind="culture", expected=200, **kwargs):
        reply = self.micro("put", f"results/{result['id']}/{kind}/", {"expected_revision": result["revision"], **data},
                           expected=expected, **kwargs)
        return reply["results"][0] if expected == 200 else reply

    def release(self, row, *, authorizer=None):
        """Submit, verify and authorize through the laboratory's own endpoints."""
        row = self.submit_result(row)
        self.review("verify", row)
        row = self.result(row, actor=authorizer or self.pathologist)
        token = self.preview(row, actor=authorizer)["confirmation"]
        self.review("authorize", row, actor=authorizer or self.pathologist, confirmation=token, confirmed=True)
        return self.result(row)

    def report(self):
        version = self.prepare()
        self.assertEqual(self.report_call("generate", row=version)["status"], "ready")
        return version


@override_settings(**ORDER_SETTINGS)
class CultureTests(MicroFixtures, TestCase):
    def setUp(self):
        self.setup_micro()

    def test_preliminary_then_final_keeps_both_and_reports_each(self):
        row = self.start()
        self.assertEqual((row["follow_up"], row["finding"]), ("", None))
        self.submit_result(row, expected=400)
        saved = self.save(row, {"stage": "preliminary", "growth": "growth", "isolates": []})
        self.assertEqual(saved["finding"]["stage"], "preliminary")
        self.assertEqual(saved["observations"][0]["text_value"],
                         "Preliminary: growth of an organism not yet identified")
        self.release(saved)
        work = self.micro("get", "worklist/")
        self.assertEqual((work["count"], work["results"][0]["stage"]), (1, "preliminary"))
        first = self.report()
        self.lifecycle("issue", first)

        update = self.start()
        self.assertEqual(update["follow_up"], "update")
        # The issued preliminary report stays in force while the final one is being entered.
        self.assertEqual(self.state(first)["blocking_reasons"], [])
        update = self.save(update, self.growth(comment="Synthetic comment"))
        self.assertEqual(self.state(first)["blocking_reasons"], [])
        self.release(update)
        self.assertEqual(self.state(first)["blocking_reasons"], ["version_ineligible"])
        second = self.report()
        self.lifecycle("amendments", second, 1, expected=200)
        self.lifecycle("issue", second, 2)
        entry = LabReportResult.objects.get(version_id=second["id"]).snapshot["specialist"]
        self.assertEqual((entry["stage"], entry["follow_up"]), ("final", "update"))
        self.assertEqual(entry["isolates"][0]["susceptibilities"][0],
                         {"antibiotic_id": self.drugs[0], "antibiotic": "Synthetic drug 1", "result": "S"})
        self.assertEqual([len(CultureFinding.objects.filter(stage=stage)) for stage in ("preliminary", "final")], [1, 1])
        self.assertEqual(self.micro("get", "worklist/")["count"], 0)
        self.assertEqual(self.micro("get", "worklist/", {"show": "all", "specialty": "culture"})["count"], 1)
        self.assertEqual(self.micro("get", "worklist/", {"show": "all", "specialty": "histopathology"})["count"], 0)
        self.assertEqual(len(self.detail_page()["results"]), 2)

    def test_final_result_is_amended_with_a_reason_and_stays_final(self):
        final = self.release(self.save(self.start(), NO_GROWTH))
        self.start_blocked_for_other_staff()
        row = self.start()
        self.assertEqual(row["follow_up"], "amendment")
        self.start(expected=409)
        self.save(row, self.growth(), expected=400)
        self.save(row, {"stage": "preliminary", "growth": "no_growth", "amendment_reason": "Late growth"}, expected=400)
        amended = self.release(self.save(row, self.growth(amendment_reason="Late growth")))
        self.assertEqual(amended["supersedes_id"], final["id"])
        old = next(entry for entry in self.detail_page()["results"] if entry["id"] == final["id"])
        self.assertEqual((old["state"], old["finding"]["growth"]), ("authorized", "no_growth"))

    def start_blocked_for_other_staff(self):
        current = self.item()
        self.micro("post", f"items/{self.item_id}/results/", {"expected_revision": current["work_revision"]},
                   actor=self.other, expected=403)

    def test_returned_follow_up_can_be_corrected(self):
        self.release(self.save(self.start(), {"stage": "preliminary", "growth": "no_growth"}))
        row = self.submit_result(self.save(self.start(), NO_GROWTH))
        self.review("return", row, reason="synthetic_value_check")
        again = self.start()
        self.assertEqual((again["follow_up"], again["number"]), ("update", 3))
        self.release(self.save(again, NO_GROWTH))

    def test_finding_rules(self):
        row = self.start()
        self.save(row, {"stage": "final", "growth": "growth"}, expected=400)
        self.save(row, {**self.growth(), "growth": "no_growth"}, expected=400)
        self.save(row, self.growth(amendment_reason="Not an amendment"), expected=400)
        twice = self.growth()
        twice["isolates"][0]["susceptibilities"] *= 2
        self.save(row, twice, expected=400)
        wrong = self.growth(results=("X",))
        self.save(row, wrong, expected=400)
        self.save(row, {"gross": "a", "microscopy": "b", "diagnosis": "c", "reported_by_id": 1,
                        "blocks": [{"number": "A1"}]}, kind="histopathology", expected=400)
        self.micro("patch", f"organisms/{self.organisms[1]}/", {"is_active": False}, actor=self.manager)
        self.save(row, self.growth(self.organisms[1]), expected=400)
        saved = self.save(row, self.growth())
        self.save(row, self.growth(), expected=409)
        # An organism retired later stays valid on the result that already names it.
        self.micro("patch", f"organisms/{self.organisms[0]}/", {"is_active": False}, actor=self.manager)
        saved = self.save(saved, self.growth(comment="Second save"))
        self.save(saved, self.growth(), actor=self.other, expected=403)
        # The laboratory's plain entry cannot bypass the structured one.
        self.edit(saved, self.observations(rows=[{
            "parameter_id": self.item()["parameters"][0]["id"], "text_value": "free text",
            "sample_assignment_ids": [self.item()["accepted_samples"][0]["id"]]}]), expected=409)
        self.assertEqual(CultureFinding.objects.count(), 2)
        self.submit_result(saved)
        self.save(saved, self.growth(), expected=409)

    def test_laboratory_screen_cannot_start_a_culture(self):
        current = self.call("post", f"items/{self.item_id}/claim/", {"expected_revision": 1})
        self.call("post", f"items/{self.item_id}/results/", {"expected_revision": current["work_revision"]}, expected=409)

    def test_catalogue_and_order_rules(self):
        self.assertEqual(self.create_test("BAD1", "culture", kind="panel").status_code, 400)
        draft = self.specialist_draft()
        draft["parameters"] = [{"code": "N", "name": "Number", "position": 1, "value_type": "decimal", "precision": 1}]
        self.assertEqual(self.create_test("BAD2", "culture", draft=draft).status_code, 400)
        self.assertEqual(self.create_test("BAD3", "radiology").status_code, 400)
        self.submit(self.payload(versions=[{"id": self.version_id}, self.test]), expected=400)

    def test_database_refuses_changes_and_unsupported_follow_ups(self):
        saved = self.save(self.start(), self.growth())
        finding = CultureFinding.objects.get()
        with self.assertRaises(AppendOnlyError):
            finding.save()
        with self.assertRaises(AppendOnlyError):
            CultureFinding.objects.all().delete()
        for table in ("culturefinding", "isolate", "susceptibility"):
            with self.subTest(table=table), self.assertRaises(IntegrityError), transaction.atomic():
                with connections["default"].cursor() as cursor:
                    cursor.execute(f"UPDATE microbiology_{table} SET created_at = now()")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Organism.objects.filter(pk=self.organisms[0]).update(name="Renamed")
        self.release(saved)
        # Content can only be written into an open result at its current revision.
        with self.assertRaises(IntegrityError), transaction.atomic():
            Isolate.objects.create(finding=finding, organism_id=self.organisms[1], position=9, facility=self.facility)
        result = LabResultSet.objects.get(pk=saved["id"])
        with self.assertRaises(IntegrityError), transaction.atomic():
            LabResultSet.objects.create(ordered_test=result.ordered_test, test_version=result.test_version, number=2,
                                        supersedes=result, entered_by=self.technologist, created_by=self.technologist,
                                        updated_by=self.technologist)

    def test_reports_print_every_part(self):
        self.release(self.save(self.start(), self.growth(*self.organisms, comment="Line one\nLine two")))
        version = self.report()
        snapshot = LabReportResult.objects.get(version_id=version["id"]).snapshot
        self.assertEqual([row["organism"] for row in snapshot["specialist"]["isolates"]],
                         ["Synthetic organism 1", "Synthetic organism 2"])
        header = self.detail(version)["snapshot"]
        for changes in ({}, {"stage": "preliminary"}, {"amendment_reason": "Synthetic reason"},
                        {"growth": "no_growth", "isolates": []}, {"isolates": []}):
            entry = {**snapshot, "specialist": {**snapshot["specialist"], **changes}}
            self.assertTrue(report_pdf.render(header, [entry]).startswith(b"%PDF-"))

    def test_antibiogram_counts_final_results_only(self):
        self.release(self.save(self.start(), self.growth(results=("S", "R"))))
        self.new_order()
        self.release(self.save(self.start(), self.growth(results=("R",))))
        self.new_order()
        self.release(self.save(self.start(), {**self.growth(results=("I",)), "stage": "preliminary"}))
        self.new_order()
        self.release(self.save(self.start(), NO_GROWTH))
        today = timezone.localdate()
        period = {"date_from": today, "date_to": today}
        data = self.micro("get", "antibiogram/", period, actor=self.doctor)
        self.assertEqual({key: data[key] for key in ("final_cultures", "cultures_with_growth", "isolates", "patients")},
                         {"final_cultures": 3, "cultures_with_growth": 2, "isolates": 2, "patients": 1})
        self.assertEqual(data["organisms"][0]["antibiotics"], [
            {"antibiotic": "Synthetic drug 1", "tested": 2, "S": 1, "I": 0, "R": 1},
            {"antibiotic": "Synthetic drug 2", "tested": 1, "S": 0, "I": 0, "R": 1}])
        self.assertIn("isolates tested against that antibiotic", data["denominator"])
        first = self.micro("get", "antibiogram/", {**period, "first_isolate_only": "true"})
        self.assertEqual((first["isolates"], first["organisms"][0]["antibiotics"][0]["tested"]), (1, 1))
        # An amendment replaces the older counts instead of adding to them.
        self.release(self.save(self.start(), self.growth(results=("S",), amendment_reason="Late growth")))
        data = self.micro("get", "antibiogram/", period)
        self.assertEqual((data["final_cultures"], data["isolates"]), (3, 3))
        yesterday = today - timedelta(days=1)
        self.assertEqual(self.micro("get", "antibiogram/", {"date_from": yesterday, "date_to": yesterday})["organisms"], [])
        self.micro("get", "antibiogram/", {"date_from": today, "date_to": yesterday}, expected=400)
        self.micro("get", "antibiogram/", {}, expected=400)
        self.patient.is_restricted = True
        self.patient.save()
        self.assertEqual(self.micro("get", "antibiogram/", period)["isolates"], 0)

    def test_permissions_per_endpoint(self):
        row = self.start()
        nurse, doctor, desk = self.nurse, self.doctor, staff(self.facility, "Front office", "lab-desk")
        entry = {"code": "X", "name": "Synthetic X"}
        for actor, method, path, data in (
            (nurse, "get", "setup/", None), (nurse, "get", "antibiogram/", None), (desk, "get", "setup/", None),
            (doctor, "get", "people/", None), (doctor, "get", "worklist/", None),
            (doctor, "get", f"items/{self.item_id}/", None),
            (self.technologist, "post", "organisms/", entry), (self.technologist, "post", "antibiotics/", entry),
            (self.technologist, "patch", f"organisms/{self.organisms[0]}/", {"is_active": False}),
            (self.technologist, "patch", f"antibiotics/{self.drugs[0]}/", {"is_active": False}),
            (doctor, "post", f"items/{self.item_id}/results/", {"expected_revision": 2}),
            (self.pathologist, "post", f"items/{self.item_id}/results/", {"expected_revision": 2}),
            (self.pathologist, "put", f"results/{row['id']}/culture/", {"expected_revision": 1, **NO_GROWTH}),
            (doctor, "put", f"results/{row['id']}/histopathology/", {}),
        ):
            with self.subTest(actor=actor.username, path=path, method=method):
                self.micro(method, path, data, actor=actor, expected=403)
        self.micro("get", "setup/", actor=self.manager)
        people = self.micro("get", "people/")
        self.assertEqual(len(people["pathologists"]), 2)
        self.assertEqual(people["my_practitioner_id"],
                         PractitionerProfile.objects.get(staff__user=self.technologist).pk)

    def test_module_switch(self):
        with self.assertRaises(ModuleLockedError):
            set_module_enabled(self.facility, "microbiology", False)
        self.release(self.save(self.start(), {"stage": "preliminary", "growth": "no_growth"}))
        with self.assertRaises(ModuleLockedError):
            set_module_enabled(self.facility, "microbiology", False)
        self.release(self.save(self.start(), NO_GROWTH))
        set_module_enabled(self.facility, "microbiology", False)
        self.micro("get", "setup/", expected=403)
        self.micro("get", "worklist/", expected=403)
        # Without the module nobody could enter the result, so the test is no longer offered.
        self.submit(self.payload(versions=[{"id": self.version_id}]), expected=409)

    def test_other_hospitals_see_nothing(self):
        tenant, other = onboard_tenant(slug="micro-b", name="Hospital B", plan_code="growth", facility_code="Z01",
                                       facility_name="Hospital B")
        lab = other.departments.create(code="LAB", name="Laboratory", is_clinical=True, tenant=tenant)
        FacilityModule.objects.filter(facility=other, module_id="laboratory").update(is_enabled=True)
        technologist = self.make_technologist("bench-b", facility=other, department=lab)
        admin = staff(other, "Hospital administrator", "admin-b")
        self.assertEqual(self.micro("get", "setup/", actor=technologist), {"organisms": [], "antibiotics": []})
        self.assertEqual(self.micro("get", "worklist/", actor=technologist)["count"], 0)
        self.micro("get", f"items/{self.item_id}/", actor=technologist, expected=404)
        self.micro("post", f"items/{self.item_id}/results/", {"expected_revision": 1}, actor=technologist, expected=404)
        self.micro("patch", f"organisms/{self.organisms[0]}/", {"is_active": False}, actor=admin, expected=404)
        today = timezone.localdate()
        self.assertEqual(self.micro("get", "antibiogram/", {"date_from": today, "date_to": today},
                                    actor=admin)["final_cultures"], 0)
        foreign = self.entry_for(admin)
        self.save(self.start(), self.growth(foreign), expected=400)

    def entry_for(self, admin):
        return self.micro("post", "organisms/", {"code": "ORG1", "name": "Synthetic organism B"}, actor=admin,
                          expected=201)["id"]

    def test_row_level_security_is_forced(self):
        with connections["default"].cursor() as cursor:
            cursor.execute("SELECT count(*) FROM pg_class WHERE relname LIKE 'microbiology\\_%%' AND relkind = 'r' "
                           "AND relrowsecurity AND relforcerowsecurity")
            self.assertEqual(cursor.fetchone()[0], 7)

    def test_duplicate_code_and_audit_without_patient_data(self):
        self.micro("post", "organisms/", {"code": "ORG1", "name": "Again"}, actor=self.manager, expected=409)
        self.micro("post", "organisms/", {"code": " ", "name": "Blank"}, actor=self.manager, expected=400)
        self.save(self.start(), self.growth(comment="Synthetic private comment"))
        events = SecurityAuditEvent.objects.filter(action__startswith="microbiology.")
        self.assertTrue(events.filter(action="microbiology.finding_saved").exists())
        text = str(list(events.values_list("metadata", flat=True)))
        self.assertNotIn("Synthetic", text)

    def test_unfinished_culture_blocks_a_patient_merge(self):
        from apps.laboratory.tests_orders import synthetic_patient
        self.release(self.save(self.start(), {"stage": "preliminary", "growth": "no_growth"}))
        self.lifecycle("issue", self.report())
        with transaction.atomic():
            _, summary = inspect_pair(self.patient, synthetic_patient(self.facility, 2), self.facility)
        self.assertIn("Unresolved laboratory orders require separate resolution.", summary["blockers"])


@override_settings(**ORDER_SETTINGS)
class HistologyTests(MicroFixtures, TestCase):
    specialty = "histopathology"

    def setUp(self):
        self.setup_micro()
        self.reporter = PractitionerProfile.objects.get(staff__user=self.pathologist)

    def finding(self, **changes):
        return {"gross": "Synthetic gross", "microscopy": "Synthetic microscopy", "diagnosis": "Synthetic diagnosis",
                "reported_by_id": self.reporter.pk, "blocks": [{"number": "A1", "slides": "A1-1, A1-2"}], **changes}

    def test_second_pathologist_authorizes_and_amendment_keeps_the_old_version(self):
        row = self.save(self.start(), self.finding(), kind="histopathology")
        self.assertEqual(row["observations"][0]["text_value"], "Diagnosis: Synthetic diagnosis")
        row = self.submit_result(row)
        self.review("verify", row)
        mine = self.result(row, actor=self.pathologist)
        self.assertIn("reporting_pathologist", mine["blocking_reasons"])
        self.preview(mine, expected=403)
        self.review("authorize", mine, actor=self.pathologist, confirmation="x" * 43, confirmed=True, expected=403)
        token = self.preview(mine, actor=self.second_pathologist)["confirmation"]
        self.review("authorize", mine, actor=self.second_pathologist, confirmation=token, confirmed=True)
        first = self.report()
        self.lifecycle("issue", first)
        amended = self.start()
        self.assertEqual(amended["follow_up"], "amendment")
        long = "\n".join(f"Synthetic line {n} " + "word " * 60 for n in range(60))[:9900]
        amended = self.save(amended, self.finding(diagnosis="Revised diagnosis", microscopy=long,
                                                  amendment_reason="Deeper sections"), kind="histopathology")
        self.release(amended, authorizer=self.second_pathologist)
        second = self.report()
        self.lifecycle("amendments", second, 1)
        self.lifecycle("issue", second, 2)
        old, new = (LabReportResult.objects.get(version_id=version["id"]).snapshot["specialist"] for version in (first, second))
        self.assertEqual((old["diagnosis"], new["diagnosis"]), ("Synthetic diagnosis", "Revised diagnosis"))
        self.assertEqual((new["amendment_reason"], new["reported_by"]), ("Deeper sections", "Synthetic lab-pathologist"))
        self.assertEqual(HistologyFinding.objects.count(), 2)

    def test_rules(self):
        row = self.start()
        technologist = PractitionerProfile.objects.get(staff__user=self.technologist)
        for changes in ({"reported_by_id": technologist.pk}, {"reported_by_id": 999999}, {"diagnosis": " "},
                        {"blocks": []}, {"blocks": [{"number": "A1"}, {"number": "A1"}]}):
            with self.subTest(changes=changes):
                self.save(row, self.finding(**changes), kind="histopathology", expected=400)
        self.save(row, NO_GROWTH, expected=400)
        PractitionerProfile.objects.filter(pk=self.reporter.pk).update(valid_until=timezone.localdate() - timedelta(days=1))
        self.save(row, self.finding(), kind="histopathology", expected=400)


@override_settings(**PORTAL_SETTINGS)
class ReleaseTests(MicroFixtures, PatientReportFixtures, TestCase):
    """Doctors and patients get these results through the laboratory's existing release rules."""

    def setUp(self):
        super().setUp()
        self.setup_specialist()

    def setup_specialist(self):
        set_module_enabled(self.facility, "microbiology", True)
        set_module_enabled(self.facility, "emr", True)
        self.organisms = [self.entry("organisms", "ORG1", "Synthetic organism 1")]
        self.drugs = [self.entry("antibiotics", "DRUG1", "Synthetic drug 1")]
        self.version_id = self.specialist_test("SPECIAL", "culture")
        self.new_order()

    def test_doctor_sees_issued_and_patient_only_disclosed(self):
        practitioner = PractitionerProfile.objects.get(staff__user=self.doctor)
        encounter = encounter_for(self.facility, self.clinic, practitioner, self.patient)
        url = f"/api/v1/laboratory/orders/encounters/{encounter.pk}/reports/"

        def doctor_reports():
            reply = client_for(self.doctor).get(url, HTTP_HOST="localhost", HTTP_X_DEPARTMENT_CODE="CLINIC")
            self.assertEqual(reply.status_code, 200, reply.data)
            return reply.data["results"]

        self.release(self.save(self.start(), self.growth()))
        version = self.report()
        self.assertEqual(doctor_reports(), [])
        self.lifecycle("issue", version)
        shown = doctor_reports()[0]["issued_snapshot"]["results"][0]
        self.assertEqual(shown["specialist"]["isolates"][0]["organism"], "Synthetic organism 1")
        self.report_access(self.route(version), expected=404)
        self.lifecycle("disclose-to-portal", version, 1)
        self.report_access(self.route(version))


@override_settings(**ORDER_SETTINGS)
class MicrobiologyConcurrencyTests(MicroFixtures, TransactionTestCase):
    def setUp(self):
        self.setup_micro()

    def race(self, *calls):
        barrier = Barrier(len(calls))

        def run(call):
            close_old_connections()
            try:
                barrier.wait(10)
                return call()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(len(calls)) as pool:
            return [future.result() for future in [pool.submit(run, call) for call in calls]]

    def post(self, method, path, data):
        return getattr(client_for(self.technologist), method)(
            API + path, data, format="json", HTTP_HOST="localhost", HTTP_X_DEPARTMENT_CODE="LAB").status_code

    def test_one_save_and_one_follow_up_win(self):
        row = self.start()
        path = f"results/{row['id']}/culture/"
        body = {"expected_revision": row["revision"], **self.growth()}
        self.assertEqual(sorted(self.race(*[lambda: self.post("put", path, body)] * 2)), [200, 409])
        self.assertEqual(CultureFinding.objects.count(), 1)
        self.release(self.detail_page()["results"][0])
        start = {"expected_revision": self.item()["work_revision"]}
        self.assertEqual(sorted(self.race(*[
            lambda: self.post("post", f"items/{self.item_id}/results/", start)] * 2)), [201, 409])
        self.assertEqual(LabResultSet.objects.filter(ordered_test_id=self.item_id).count(), 2)


class EmptyHospitalTests(TestCase):
    """P1 modules are on from the first day, before anyone has set anything up."""

    def test_new_hospital_starts_with_empty_lists(self):
        from apps.identity.rbac import sync_rbac
        sync_rbac()
        _, facility = onboard_tenant(slug="micro-new", name="New", plan_code="growth", facility_code="N01", facility_name="New")
        reply = client_for(staff(facility, "Hospital administrator", "new-admin")).get(API + "setup/")
        self.assertEqual((reply.status_code, reply.data), (200, {"organisms": [], "antibiotics": []}))
        self.assertEqual(selectors.module_blocker(facility), "")
        self.assertFalse(services.practitioners(facility, "Pathologist").exists())
