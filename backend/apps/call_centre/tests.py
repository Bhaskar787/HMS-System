"""Enquiry log, call backs and booking from a call. Synthetic callers and patients only."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time, timedelta
from threading import Barrier

from django.db import IntegrityError, close_old_connections, connection, connections, transaction
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from apps.core.errors import AppendOnlyError, ModuleLockedError
from apps.core.models import SecurityAuditEvent
from apps.core.modules import set_module_enabled
from apps.core.tenants import onboard_tenant
from apps.emergency.tests_base import EmergencyBase
from apps.identity.models import PractitionerProfile
from apps.patients.merge_services import inspect_pair
from apps.patients.models import Patient, PatientContact
from apps.scheduling.models import Appointment, DoctorSchedule, Slot

from . import selectors
from .models import Enquiry, EnquiryEvent


class CallFixtures(EmergencyBase):
    def setUp(self):
        super().setUp()
        set_module_enabled(self.facility, "call_centre", True)
        set_module_enabled(self.facility, "appointments", True)
        self.other_desk = self.staff("desk2", "Front office")
        self.today = timezone.localdate()
        self.tomorrow = self.today + timedelta(days=1)

    def api(self, method, path, body=None, *, user=None, expect=200, facility=None, **headers):
        client = self.client_for(user or self.desk, facility=facility, **headers)
        response = getattr(client, method)("/api/v1/call-centre/" + path, body, **({} if method == "get" else {"format": "json"}))
        self.assertEqual(response.status_code, expect, getattr(response, "data", response))
        return response.data

    def log(self, expect=201, **changes):
        return self.api("post", "enquiries/", {
            "caller_name": "Synthetic caller", "caller_phone": "9800000001", "purpose": "appointment",
            "follow_up_on": self.tomorrow, **changes}, expect=expect)

    def act(self, enquiry, action, expect=200, **body):
        return self.api("post", f"enquiries/{enquiry['id']}/{action}/", {"expected_version": enquiry["version"], **body},
                        expect=expect)

    def slots(self, count=2, *, doctor=None):
        practitioner = PractitionerProfile.objects.get(staff__user=doctor or self.doctor)
        schedule = DoctorSchedule.objects.create(
            facility=self.facility, department=self.ward, practitioner=practitioner,
            weekday=(self.tomorrow.weekday() + 1) % 7, start_time=time(9), end_time=time(12), slot_minutes=10,
            valid_from=self.today, room="Room 3")
        start = timezone.make_aware(datetime.combine(self.tomorrow, time(9)))
        return [Slot.objects.create(
            schedule=schedule, facility=self.facility, department=self.ward, practitioner=practitioner,
            start_at=start + timedelta(minutes=10 * n), end_at=start + timedelta(minutes=10 * (n + 1)))
            for n in range(count)]


class EnquiryTests(CallFixtures, TestCase):
    def test_new_hospital_starts_empty(self):
        self.assertEqual(self.api("get", "enquiries/")["results"], [])
        self.assertEqual(self.api("get", "availability/", {"date": self.today}), [])
        self.assertEqual({row["name"] for row in self.api("get", "staff/")}, {"Synthetic desk", "Synthetic desk2"})

    def test_a_call_is_closed_or_has_a_day_to_call_back(self):
        answered = self.log(outcome="answered", follow_up_on=None, caller_phone="")
        self.assertEqual((answered["status"], answered["number"]), ("closed", f"ENQ-{self.today.year}-000001"))
        for changes in ({"follow_up_on": None}, {"outcome": "answered"}, {"caller_phone": ""}, {"caller_phone": "12"},
                        {"follow_up_on": self.today - timedelta(days=1)}, {"purpose": "gossip"}, {"caller_name": " "},
                        {"outcome": "booked", "follow_up_on": None}, {"assigned_to_id": self.nurse.pk},
                        {"assigned_to_id": 999999}):
            with self.subTest(changes=changes):
                self.log(expect=400, **changes)
        waiting = self.log(assigned_to_id=self.other_desk.pk)
        self.assertEqual((waiting["status"], waiting["assigned_to"]["name"]), ("open", "Synthetic desk2"))
        self.act(waiting, "calls", expect=400, reached=True)
        self.act(waiting, "calls", expect=400, reached=False, outcome="answered")
        self.act(waiting, "calls", expect=400, reached=True, outcome="not_reached")
        later = self.act(waiting, "calls", reached=False, note="No reply", follow_up_on=self.tomorrow)
        self.act(waiting, "calls", expect=409, reached=True, outcome="answered")
        moved = self.act(later, "assign", assigned_to_id=None)
        done = self.act(moved, "calls", reached=True, outcome="answered")
        self.assertEqual([row["kind"] for row in done["events"]], ["logged", "no_answer", "assigned", "reached"])
        self.assertEqual((done["status"], done["follow_up_on"]), ("closed", None))
        self.act(done, "calls", expect=409, reached=True, outcome="answered")

    def test_worklist_filters(self):
        late = self.log(caller_name="Late caller", assigned_to_id=self.desk.pk)
        Enquiry.objects.filter(pk=late["id"]).update(follow_up_on=self.today - timedelta(days=2))
        self.log(caller_name="Today caller", follow_up_on=self.today, caller_phone="+977 9800000002")
        self.log(caller_name="Later caller")
        self.log(caller_name="Done caller", outcome="answered", follow_up_on=None)

        def names(**query):
            return [row["caller_name"] for row in self.api("get", "enquiries/", query)["results"]]
        self.assertEqual(names(status="open"), ["Late caller", "Today caller", "Later caller"])
        self.assertEqual(names(status="open", due="overdue"), ["Late caller"])
        self.assertEqual(names(status="open", due="today"), ["Late caller", "Today caller"])
        self.assertEqual(names(mine="true"), ["Late caller"])
        self.assertEqual(names(search="9800000002"), ["Today caller"])
        self.assertEqual(names(search="ENQ-%s-000004" % self.today.year), ["Done caller"])
        self.assertEqual(self.api("get", "enquiries/", {"page_size": 1})["count"], 4)
        self.api("get", "enquiries/", {"due": "someday"}, expect=400)

    def test_patient_link_follows_visibility_and_shows_little(self):
        patient = self.patient("Visible Example Rai")
        PatientContact.objects.create(patient=patient, kind="mobile", value="9800000777", is_primary=True)
        found = self.api("get", "patients/", {"q": "Visible Example"})
        self.assertEqual(found, [{"id": str(patient.pk), "uhid": patient.uhid, "name": patient.name, "phone_ending": "777"}])
        self.api("get", "patients/", {}, expect=400)
        linked = self.act(self.log(), "patient", patient_id=str(patient.pk))
        self.assertEqual(linked["patient"], {"id": str(patient.pk), "uhid": patient.uhid, "name": patient.name})
        Patient.objects.filter(pk=patient.pk).update(is_restricted=True)
        listed = self.api("get", "enquiries/")
        self.assertEqual((listed["results"], listed["hidden_count"]), ([], 1))
        self.assertEqual(self.api("get", "enquiries/", {"search": "Synthetic caller"})["hidden_count"], 0)
        self.api("get", f"enquiries/{linked['id']}/", expect=404)
        self.act(linked, "calls", expect=404, reached=True, outcome="answered")
        self.assertEqual(self.api("get", "patients/", {"q": "Visible Example"}), [])
        self.act(self.log(), "patient", expect=404, patient_id=str(patient.pk))
        self.log(expect=404, patient_id=str(patient.pk))

    def test_department_limited_staff_cannot_reach_other_patients(self):
        limited = self.staff("limited", "Front office", department=self.er)
        linked = self.log(patient_id=str(self.patient().pk))
        self.log(caller_name="General question")
        rows = self.api("get", "enquiries/", user=limited, HTTP_X_DEPARTMENT_CODE="ER")
        self.assertEqual([row["caller_name"] for row in rows["results"]], ["General question"])
        self.api("get", f"enquiries/{linked['id']}/", user=limited, expect=404, HTTP_X_DEPARTMENT_CODE="ER")

    def test_permissions_module_and_isolation(self):
        row = self.log()
        writes = [("enquiries/", {}), *((f"enquiries/{row['id']}/{name}/", {}) for name in ("calls", "assign", "patient", "booking"))]
        reads = ["enquiries/", f"enquiries/{row['id']}/", "staff/", "availability/", "patients/"]
        for path in reads:
            self.api("get", path, user=self.nurse, expect=403)
        for path, body in writes:
            self.api("post", path, body, user=self.nurse, expect=403)
            self.api("post", path, body, user=self.admin, expect=403)
        self.api("get", "enquiries/", user=self.admin)
        self.api("get", "patients/", {"q": "Example"}, user=self.admin, expect=403)
        with self.assertRaises(ModuleLockedError):
            set_module_enabled(self.facility, "call_centre", False)

        _, other = onboard_tenant(slug="er-b", name="ER B", plan_code="growth", facility_code="E02", facility_name="ER B")
        set_module_enabled(other, "call_centre", True)
        stranger = self.staff("stranger", "Front office", facility=other)
        self.assertEqual(self.api("get", "enquiries/", user=stranger, facility=other)["count"], 0)
        self.api("get", f"enquiries/{row['id']}/", user=stranger, facility=other, expect=404)
        self.api("post", f"enquiries/{row['id']}/calls/", {"expected_version": 1, "reached": True, "outcome": "answered"},
                 user=stranger, facility=other, expect=404)
        self.assertNotIn(stranger, selectors.call_takers(self.facility))

        self.act(row, "calls", reached=True, outcome="answered")
        set_module_enabled(self.facility, "call_centre", False)
        for path in reads:
            self.api("get", path, expect=403)

    def test_booking_uses_scheduling_and_closes_the_call(self):
        slot, second = self.slots()
        patient = self.patient()
        row = self.log()
        self.act(row, "booking", expect=400, slot_id=slot.pk)
        row = self.act(row, "patient", patient_id=str(patient.pk))
        booked = self.act(row, "booking", slot_id=slot.pk)
        self.assertEqual((booked["status"], booked["outcome"], booked["appointment"]["doctor"]),
                         ("closed", "booked", "Synthetic doctor"))
        self.assertEqual(self.act(row, "booking", slot_id=slot.pk)["version"], booked["version"])
        appointment = Appointment.objects.get()
        self.assertEqual((appointment.channel, appointment.patient_id), ("phone", patient.pk))
        # Scheduling's own refusals come back as they are and leave the call open.
        again = self.log(patient_id=str(patient.pk))
        refusal = self.act(again, "booking", expect=409, slot_id=second.pk)
        self.assertIn("already has an appointment", str(refusal["detail"]))
        self.act(again, "booking", expect=409, slot_id=999999)
        self.assertEqual(self.api("get", f"enquiries/{again['id']}/")["status"], "open")
        set_module_enabled(self.facility, "appointments", False)
        self.act(again, "booking", expect=403, slot_id=second.pk)
        self.api("get", "availability/", {"date": self.tomorrow}, expect=403)

    def test_availability_has_no_patient_data(self):
        slot, _ = self.slots()
        self.slots(1, doctor=self.other_doctor)
        Slot.objects.filter(practitioner__staff__user=self.other_doctor).update(is_blocked=True)
        patient = self.patient()
        self.act(self.log(patient_id=str(patient.pk)), "booking", slot_id=slot.pk)
        rows = self.api("get", "availability/", {"date": self.tomorrow})
        self.assertEqual([(row["doctor"], row["free_slots"], row["is_away"]) for row in rows],
                         [("Synthetic doctor", 1, False), ("Synthetic doctor2", 0, True)])
        self.assertEqual(rows[0]["sessions"], [{"start": "09:00:00", "end": "12:00:00", "walk_in": False, "room": "Room 3"}])
        self.assertNotIn(patient.uhid, str(rows))
        self.assertEqual(len(self.api("get", "availability/", {"date": self.tomorrow, "department_id": self.ward.pk})), 2)
        self.assertEqual(self.api("get", "availability/", {"date": self.tomorrow, "department_id": self.er.pk}), [])
        self.api("get", "availability/", {"date": "soon"}, expect=400)

    def test_merge_waits_for_open_calls_and_history_follows(self):
        source, survivor = self.patient("Merge Source Rai"), self.patient("Merge Target Rai")
        row = self.log(patient_id=str(source.pk))
        with transaction.atomic():
            _, summary = inspect_pair(source, survivor, self.facility)
        self.assertIn("Open call centre enquiries exist. Close them first.", summary["blockers"])
        self.act(row, "calls", reached=True, outcome="answered")
        with transaction.atomic():
            _, summary = inspect_pair(source, survivor, self.facility)
        self.assertNotIn("Open call centre enquiries exist. Close them first.", summary["blockers"])
        Patient.objects.filter(pk=source.pk).update(status="merged", merged_into=survivor)
        self.assertEqual(self.api("get", f"enquiries/{row['id']}/")["patient"]["uhid"], survivor.uhid)
        self.log(expect=404, patient_id=str(source.pk))

    def test_history_is_append_only_and_audit_has_no_caller_data(self):
        self.log(notes="Synthetic private note")
        with self.assertRaises(AppendOnlyError):
            EnquiryEvent.objects.update(note="changed")
        with self.assertRaises(IntegrityError), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("UPDATE call_centre_enquiryevent SET note = 'changed'")
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM pg_class WHERE relname LIKE 'call_centre\\_%%' AND relkind = 'r' "
                           "AND relrowsecurity AND relforcerowsecurity")
            self.assertEqual(cursor.fetchone()[0], 2)
        events = str(list(SecurityAuditEvent.objects.filter(action__startswith="call_centre.").values_list("metadata", flat=True)))
        self.assertNotIn("Synthetic", events)
        self.assertNotIn("9800000001", events)


class CallConcurrencyTests(CallFixtures, TransactionTestCase):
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
            return sorted(future.result() for future in [pool.submit(run, call) for call in calls])

    def send(self, row, action, **body):
        return self.client_for(self.desk).post(f"/api/v1/call-centre/enquiries/{row['id']}/{action}/", {
            "expected_version": row["version"], **body}, format="json").status_code

    def test_two_calls_cannot_take_one_slot(self):
        slot = self.slots(1)[0]
        rows = [self.log(patient_id=str(self.patient(name).pk)) for name in ("First Example Rai", "Second Example Rai")]
        self.assertEqual(self.race(*[lambda row=row: self.send(row, "booking", slot_id=slot.pk) for row in rows]), [200, 409])
        self.assertEqual(Appointment.objects.count(), 1)
        self.assertEqual(Enquiry.objects.filter(status="open").count(), 1)

    def test_two_people_cannot_close_one_call(self):
        row = self.log()
        self.assertEqual(self.race(*[lambda: self.send(row, "calls", reached=True, outcome="answered")] * 2), [200, 409])
        self.assertEqual(EnquiryEvent.objects.filter(kind="reached").count(), 1)

    def test_numbers_are_unique_under_load(self):
        def log():
            return self.client_for(self.desk).post("/api/v1/call-centre/enquiries/", {
                "caller_name": "Synthetic caller", "purpose": "other", "outcome": "answered"}, format="json").status_code
        self.assertEqual(self.race(*[log] * 4), [201] * 4)
        self.assertEqual(Enquiry.objects.values("number").distinct().count(), 4)
