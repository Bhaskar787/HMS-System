import datetime as dt

from django.apps import apps
from django.contrib.auth.models import Group
from apps.identity.rbac import sync_rbac
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from django.core.exceptions import ValidationError
from rest_framework.test import APIClient

from .models import Appointment, DoctorSchedule, Slot
from .services import generate_slots, weekday_of

def make_staff(username, role, facility):
    """A user with one role at the facility (same set-up as the patients tests)."""
    StaffProfile = apps.get_model("identity", "StaffProfile")
    RoleAssignment = apps.get_model("identity", "RoleAssignment")
    user = get_user_model().objects.create_user(username=username, password="x")
    StaffProfile.objects.create(staff_code=username.upper(), full_name=username, user=user, facility=facility)
    RoleAssignment.objects.create(
        user=user, group=Group.objects.get(name=role), facility=facility, valid_from=timezone.localdate(),
    )
    return user
class AppointmentApiTests(TestCase):
    def setUp(self):
        self.day = timezone.localdate() + dt.timedelta(days=7)          # a date safely in the future
        DoctorSchedule.objects.create(
            facility_id=1, department_id=1, practitioner_id=1,
            weekday=weekday_of(self.day), start_time=dt.time(9), end_time=dt.time(12),
            slot_minutes=10, valid_from=timezone.localdate(),
        )
        generate_slots(self.day, self.day)                               # 18 slots
        self.slots = list(Slot.objects.order_by("start_at"))
        sync_rbac()                                                      # roles and permissions
        self.facility = apps.get_model("core", "Facility").objects.create(
            code="A01", name="Main Hospital", group_code="A01",
        )
        self.front_office = make_staff("front", "Front office", self.facility)   # may book
        self.doctor = make_staff("doctor", "Doctor", self.facility)               # may only look
        self.pharmacist = make_staff("pharma", "Pharmacist", self.facility)       # no access
        self.client = APIClient()
        self.client.credentials(HTTP_X_FACILITY_CODE="A01")
        self.client.force_authenticate(self.front_office)                # skip the login step in tests                        # skip the login step in tests

    def free(self):
        return self.client.get("/api/v1/scheduling/slots/free/", {"practitioner_id": 1, "date": self.day})

    def book(self, patient_id, slot, channel="counter"):
        return self.client.post(
            "/api/v1/scheduling/appointments/",
            {"patient_id": patient_id, "slot_id": slot.id, "channel": channel}, format="json",
        )

    def test_login_required(self):
        self.assertIn(APIClient().get("/api/v1/scheduling/appointments/").status_code, (401, 403))

    def test_free_slots_lists_18(self):
        response = self.free()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 18)

    def test_book_then_slot_disappears_from_free_list(self):
        response = self.book(101, self.slots[0])
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["status"], "booked")
        self.assertEqual(len(self.free().json()), 17)

    def test_double_booking_returns_409(self):
        self.book(101, self.slots[0])                                                                               
        response = self.book(202, self.slots[0])
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"], "This slot is already booked.")

    def test_bad_input_returns_400(self):
        response = self.client.post("/api/v1/scheduling/appointments/", {"slot_id": "abc"}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_cancel_check_in_complete(self):
        appt = self.book(101, self.slots[0]).json()                            
        url = f"/api/v1/scheduling/appointments/{appt['id']}"
        cancel = self.client.post(f"{url}/cancel/", {"reason": "Patient called"}, format="json")
        self.assertEqual(cancel.json()["status"], "cancelled")
        appt2 = self.book(202, self.slots[0]).json()                     # slot is free again                                  
        url2 = f"/api/v1/scheduling/appointments/{appt2['id']}"
        self.assertEqual(self.client.post(f"{url2}/check-in/").json()["status"], "checked_in")
        self.client.force_authenticate(self.doctor)                      # the doctor takes over
        self.assertEqual(self.client.post(f"{url2}/start-consultation/").json()["status"], "in_consultation")
        self.assertEqual(self.client.post(f"{url2}/complete/").json()["status"], "completed")
    
    def test_online_hold_and_confirm(self):                                              
        held = self.book(301, self.slots[0], channel="online").json()
        self.assertEqual(held["status"], "held")                                                                                                                                                                                                       
        self.assertEqual(len(self.free().json()), 17)                    # a live hold occupies the slot
        confirmed = self.client.post(f"/api/v1/scheduling/appointments/{held['id']}/confirm/")
        self.assertEqual(confirmed.json()["status"], "booked")

    def test_expired_hold_frees_slot_and_confirm_fails(self):
        held = self.book(301, self.slots[0], channel="online").json()
        Appointment.objects.filter(pk=held["id"]).update(hold_expires_at=timezone.now() - dt.timedelta(seconds=1))
        self.assertEqual(len(self.free().json()), 18)                    # expired hold counts as free
        response = self.client.post(f"/api/v1/scheduling/appointments/{held['id']}/confirm/")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(Appointment.objects.get(pk=held["id"]).status, "expired")

    def test_unknown_appointment_returns_404(self):
        self.assertEqual(self.client.post("/api/v1/scheduling/appointments/99999/check-in/").status_code, 404)

    def test_list_filtered_by_patient(self):
        self.book(101, self.slots[0])
        self.book(202, self.slots[1])
        response = self.client.get("/api/v1/scheduling/appointments/", {"patient_id": 101})
        self.assertEqual(len(response.json()), 1)
        
    def test_doctor_can_view_free_slots_but_not_book(self):
        self.client.force_authenticate(self.doctor)
        self.assertEqual(self.free().status_code, 200)
        self.assertEqual(self.book(101, self.slots[0]).status_code, 403)

    def test_pharmacist_cannot_see_appointments(self):
        self.client.force_authenticate(self.pharmacist)
        self.assertEqual(self.free().status_code, 403)
        
        
    # --- no-show ---

    def move_slot_to_past(self, slot, minutes_ago):
        """We can't book a past slot, so book first, then pretend time has passed."""
        start = timezone.now() - dt.timedelta(minutes=minutes_ago)
        Slot.objects.filter(pk=slot.pk).update(start_at=start, end_at=start + dt.timedelta(minutes=10))

    def no_show(self, appt_id):
        return self.client.post(f"/api/v1/scheduling/appointments/{appt_id}/no-show/")

    def test_no_show_after_grace_period(self):
        appt = self.book(101, self.slots[0]).json()
        self.move_slot_to_past(self.slots[0], minutes_ago=45)
        response = self.no_show(appt["id"])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "no_show")

    def test_no_show_too_early_is_refused(self):
        appt = self.book(101, self.slots[0]).json()
        self.move_slot_to_past(self.slots[0], minutes_ago=10)          # only 10 minutes late
        self.assertEqual(self.no_show(appt["id"]).status_code, 409)

    def test_checked_in_patient_cannot_be_no_show(self):
        appt = self.book(101, self.slots[0]).json()
        self.client.post(f"/api/v1/scheduling/appointments/{appt['id']}/check-in/")
        self.move_slot_to_past(self.slots[0], minutes_ago=45)
        self.assertEqual(self.no_show(appt["id"]).status_code, 409)

    def test_doctor_cannot_mark_no_show(self):
        appt = self.book(101, self.slots[0]).json()
        self.move_slot_to_past(self.slots[0], minutes_ago=45)
        self.client.force_authenticate(self.doctor)                      # read-only role
        self.assertEqual(self.no_show(appt["id"]).status_code, 403)

    def test_nightly_job_marks_only_late_bookings(self):
        late = self.book(101, self.slots[0]).json()
        future = self.book(202, self.slots[1]).json()
        self.move_slot_to_past(self.slots[0], minutes_ago=45)
        call_command("mark_no_shows", verbosity=0)
        self.assertEqual(Appointment.objects.get(pk=late["id"]).status, "no_show")
        self.assertEqual(Appointment.objects.get(pk=future["id"]).status, "booked")
     
     # --- in consultation ---
     
    def checked_in(self):
        appt = self.book(101, self.slots[0]).json()
        self.client.post(f"/api/v1/scheduling/appointments/{appt['id']}/check-in/")
        return f"/api/v1/scheduling/appointments/{appt['id']}"

    def test_front_office_cannot_start_consultation(self):
        url = self.checked_in()                                          # still front office
        self.assertEqual(self.client.post(f"{url}/start-consultation/").status_code, 403)

    def test_must_check_in_before_consultation(self):
        appt = self.book(101, self.slots[0]).json()
        self.client.force_authenticate(self.doctor)
        response = self.client.post(f"/api/v1/scheduling/appointments/{appt['id']}/start-consultation/")
        self.assertEqual(response.status_code, 409)

    def test_cannot_complete_without_consultation(self):
        url = self.checked_in()
        self.client.force_authenticate(self.doctor)
        self.assertEqual(self.client.post(f"{url}/complete/").status_code, 409)

    def test_in_consultation_still_occupies_the_slot(self):
        url = self.checked_in()
        self.client.force_authenticate(self.doctor)
        self.client.post(f"{url}/start-consultation/")
        self.client.force_authenticate(self.front_office)
        self.assertEqual(self.book(202, self.slots[0]).status_code, 409)
        self.assertEqual(len(self.free().json()), 17)

    
    # --- reschedule ---

    def reschedule(self, appt_id, slot):
        return self.client.post(
            f"/api/v1/scheduling/appointments/{appt_id}/reschedule/", {"slot_id": slot.id}, format="json",
        )

    def test_reschedule_moves_to_new_slot(self):
        old = self.book(101, self.slots[0]).json()
        response = self.reschedule(old["id"], self.slots[5])
        self.assertEqual(response.status_code, 200)
        new = response.json()
        self.assertEqual(new["slot"], self.slots[5].id)
        self.assertEqual(new["status"], "booked")
        self.assertEqual(new["rescheduled_from"], old["id"])
        self.assertEqual(Appointment.objects.get(pk=old["id"]).status, "rescheduled")
        free_ids = [s["id"] for s in self.free().json()]
        self.assertIn(self.slots[0].id, free_ids)                    # old slot is free again
        self.assertNotIn(self.slots[5].id, free_ids)                 # new slot is taken

    def test_reschedule_same_doctor_same_day_is_allowed(self):
        old = self.book(101, self.slots[0]).json()                   # one-per-day rule must not block it
        self.assertEqual(self.reschedule(old["id"], self.slots[1]).status_code, 200)

    def test_reschedule_to_taken_slot_changes_nothing(self):
        mine = self.book(101, self.slots[0]).json()
        self.book(202, self.slots[1])                                # someone else has slot 1
        self.assertEqual(self.reschedule(mine["id"], self.slots[1]).status_code, 409)
        self.assertEqual(Appointment.objects.get(pk=mine["id"]).status, "booked")   # rolled back

    def test_cannot_reschedule_after_check_in(self):
        appt = self.book(101, self.slots[0]).json()
        self.client.post(f"/api/v1/scheduling/appointments/{appt['id']}/check-in/")
        self.assertEqual(self.reschedule(appt["id"], self.slots[1]).status_code, 409)

    def test_paid_online_booking_stays_booked_after_reschedule(self):
        held = self.book(301, self.slots[0], channel="online").json()
        self.client.post(f"/api/v1/scheduling/appointments/{held['id']}/confirm/")
        new = self.reschedule(held["id"], self.slots[2]).json()
        self.assertEqual(new["status"], "booked")
        self.assertIsNone(new["hold_expires_at"])

    def test_doctor_cannot_reschedule(self):
        appt = self.book(101, self.slots[0]).json()
        self.client.force_authenticate(self.doctor)
        self.assertEqual(self.reschedule(appt["id"], self.slots[1]).status_code, 403)
class ScheduleOverlapTests(TestCase):
    """One doctor can't have two sessions at the same time."""

    def make(self, **changes):
        data = dict(
            facility_id=1, department_id=1, practitioner_id=1, weekday=0,
            start_time=dt.time(9), end_time=dt.time(12), slot_minutes=10,
            valid_from=dt.date(2026, 12, 1),
        )
        data.update(changes)
        schedule = DoctorSchedule(**data)
        schedule.full_clean()          # the same checks the admin form runs
        schedule.save()
        return schedule

    def test_overlapping_time_refused(self):
        self.make()                                                   # Sunday 9-12
        with self.assertRaises(ValidationError):
            self.make(start_time=dt.time(11), end_time=dt.time(13))   # Sunday 11-13

    def test_session_inside_another_refused(self):
        self.make()
        with self.assertRaises(ValidationError):
            self.make(start_time=dt.time(10), end_time=dt.time(11))

    def test_back_to_back_sessions_allowed(self):
        self.make()                                                   # 9-12
        self.make(start_time=dt.time(12), end_time=dt.time(14))       # 12-14 starts as the first ends
        self.assertEqual(DoctorSchedule.objects.count(), 2)

    def test_afternoon_session_allowed(self):
        self.make()
        self.make(start_time=dt.time(14), end_time=dt.time(17))
        self.assertEqual(DoctorSchedule.objects.count(), 2)

    def test_other_weekday_or_doctor_allowed(self):
        self.make()
        self.make(weekday=1)                                          # Monday
        self.make(practitioner_id=2)                                  # another doctor
        self.assertEqual(DoctorSchedule.objects.count(), 3)

    def test_dates_that_do_not_overlap_allowed(self):
        self.make(valid_to=dt.date(2026, 12, 31))                     # old timetable ends 31 Dec
        self.make(valid_from=dt.date(2027, 1, 1), start_time=dt.time(10), end_time=dt.time(13))
        self.assertEqual(DoctorSchedule.objects.count(), 2)

    def test_inactive_schedule_does_not_block(self):
        self.make(is_active=False)
        self.make()
        self.assertEqual(DoctorSchedule.objects.count(), 2)

    def test_editing_a_schedule_does_not_clash_with_itself(self):
        schedule = self.make()
        schedule.end_time = dt.time(13)
        schedule.full_clean()                                         # no error        
    