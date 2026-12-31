"""Walk-in ticket rules. Views only translate HTTP; every rule lives here."""

import datetime as dt
import secrets
from dataclasses import dataclass
from decimal import Decimal

from django.conf import settings
from django.db import IntegrityError, connection, transaction
from django.db.models import Case, IntegerField, Max, Value, When
from django.utils import timezone

from apps.core.audit import record_security_event
from apps.emr import services as emr

from apps.patients.models import Patient
from apps.patients.selectors import visible_patient_queryset
from apps.identity.models import PractitionerProfile, StaffProfile
from apps.identity.selectors import active_role_assignments
from django.db.models import F, Q
from .authorization import authorize_department, doctor_authority, queue_patients, scoped_departments
from apps.scheduling import selectors as scheduling
from apps.scheduling.services import weekday_of

from .models import WalkInTicket

LOOKAHEAD_DAYS = 7          # today or up to 7 days ahead
LOCK_NAMESPACE = 7301       # first key of the Postgres lock; second key is the doctor's id


class QueueError(Exception):
    """A queue rule said no. The message is safe to show staff."""


@dataclass
class SessionOpening:
    """One walk-in session on one date that can still take a ticket."""

    schedule: object
    day: dt.date
    start_at: dt.datetime
    end_at: dt.datetime
    cutoff_at: dt.datetime
    capacity: int
    used: int                 # tickets that still take a place (all except cancelled)
    next_token_number: int    # numbers are never reused, even after a cancel

    @property
    def tickets_left(self):
        return self.capacity - self.used

    def approx_time(self, now):
        """Session start + tickets ahead x minutes per patient; never earlier than now."""
        estimate = self.start_at + dt.timedelta(minutes=self.used * self.schedule.slot_minutes)
        if now > estimate:
            estimate = now.replace(second=0, microsecond=0) + dt.timedelta(minutes=1)
        return estimate

def _emr(action, ticket):
    """Tell EMR about this visit in the same transaction (plain values only, ADR-001)."""
    visit = emr.Visit(
        facility_id=ticket.facility_id, department_id=ticket.department_id, patient_id=ticket.patient_id,
        practitioner_id=ticket.practitioner_id, walk_in_ticket_id=ticket.pk,
        fee_collected=ticket.fee_npr > 0,  # taken at the desk when the ticket was issued
    )
    try:
        return action(visit)
    except emr.EncounterError as problem:
        raise QueueError(str(problem)) from problem


def _bounds(schedule, day):
    tz = timezone.get_current_timezone()
    start = dt.datetime.combine(day, schedule.start_time, tzinfo=tz)
    end = dt.datetime.combine(day, schedule.end_time, tzinfo=tz)
    return start, end


def _runs_on(schedule, day):
    return (
        weekday_of(day) == schedule.weekday
        and schedule.valid_from <= day
        and (schedule.valid_to is None or day <= schedule.valid_to)
    )


def next_walk_in_session(practitioner_id, facility_id, now=None, department_id=None):
    """The doctor's first walk-in session, from now up to 7 days ahead, that is
    before its cut-off and not full. None if there is no such session."""
    now = timezone.localtime(now or timezone.now())
    today = now.date()
    last_day = today + dt.timedelta(days=LOOKAHEAD_DAYS)
    sessions = list(scheduling.walk_in_sessions(practitioner_id, facility_id, today, last_day))

    for offset in range(LOOKAHEAD_DAYS + 1):
        day = today + dt.timedelta(days=offset)
        for schedule in sessions:                       # already in start-time order
            if department_id is not None and schedule.department_id != department_id:
                continue
            staff = schedule.practitioner.staff
            if (not staff.user_id or not active_role_assignments(staff.user).filter(
                facility_id=facility_id, group__name="Doctor"
            ).filter(Q(department__isnull=True) | Q(department_id=schedule.department_id))
                .filter(Q(valid_to__isnull=True) | Q(valid_to__gte=day)).exists()
                or (schedule.practitioner.valid_until and schedule.practitioner.valid_until < day)):
                continue
            if not _runs_on(schedule, day):
                continue
            start, end = _bounds(schedule, day)
            cutoff_at = end - dt.timedelta(minutes=schedule.walk_in_cutoff_minutes)
            if now >= cutoff_at:
                continue                                # no new tickets near the end
            tickets = WalkInTicket.objects.filter(schedule=schedule, session_date=day)
            used = tickets.exclude(status=WalkInTicket.Status.CANCELLED).count()
            if used >= schedule.walk_in_capacity:
                continue                                # full
            highest = tickets.aggregate(n=Max("token_number"))["n"] or 0
            return SessionOpening(
                schedule=schedule, day=day, start_at=start, end_at=end, cutoff_at=cutoff_at,
                capacity=schedule.walk_in_capacity, used=used, next_token_number=highest + 1,
            )
    return None


def _lock_doctor_tickets(practitioner_id):
    """Only one desk at a time gives out this doctor's tickets (released at commit).
    Like the slot lock in booking: a second desk waits here for a moment."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s, %s)", [LOCK_NAMESPACE, practitioner_id])


def audit_queue(action, resource, *, request=None, actor_id=None, previous=None, current=None):
    """Mandatory, allowlisted audit data. Call inside the mutation transaction."""
    metadata = {"department_id": str(resource.department_id)}
    if previous is not None:
        metadata["previous_status"] = previous
    if current is not None:
        metadata["status"] = current
    actor = request.user if request is not None else None
    if actor is None and actor_id is not None:
        from django.contrib.auth import get_user_model
        actor = get_user_model().objects.get(pk=actor_id)
    metadata["source"] = "staff" if actor is not None else "system"
    record_security_event(
        request=None, actor=actor,
        facility=resource.facility, action=action, result="success",
        resource_type="walk_in_ticket" if isinstance(resource, WalkInTicket) else "display_board",
        resource_id=resource.pk, metadata=metadata,
    )


def _new_public_code():
    return secrets.token_urlsafe(9)                    # 12 characters, hard to guess


@transaction.atomic
def issue_ticket(patient_id, practitioner_id, facility, *, scope, department_id=None, priority_reason="",
                 payment_reference="", now=None, request=None):
    """Issue a ticket only within the caller's current explicit queue scope."""
    from apps.scheduling.services import _lock_practitioner, _share_lock
    from rest_framework.exceptions import PermissionDenied

    if scope.permission != "queue.write" or scope.facility_id != facility.pk:
        raise PermissionDenied("No queue authority for this facility.")
    if department_id is not None and scope.department_id is not None and department_id != scope.department_id:
        raise PermissionDenied("No queue authority for this department.")
    now = timezone.localtime(now or timezone.now())
    if priority_reason not in WalkInTicket.Priority.values:
        raise QueueError("Unknown priority reason.")

    # Match booking's practitioner lock before taking the token-allocation lock.
    try:
        _lock_practitioner(practitioner_id)
    except PractitionerProfile.DoesNotExist as error:
        raise QueueError("This doctor has no available walk-in session.") from error
    _lock_doctor_tickets(practitioner_id)
    opening = next_walk_in_session(practitioner_id, facility.pk, now=now,
                                   department_id=department_id or scope.department_id)
    if opening is None:
        raise QueueError(
            f"This doctor has no walk-in session with tickets left in the next {LOOKAHEAD_DAYS} days."
        )
    schedule = opening.schedule
    actor, _ = authorize_department(scope, schedule.department, lock=True)
    _share_lock(type(schedule), schedule.pk)
    _share_lock(StaffProfile, schedule.practitioner.staff_id)
    staff = StaffProfile.objects.get(pk=schedule.practitioner.staff_id)
    from django.contrib.auth import get_user_model
    _share_lock(get_user_model(), staff.user_id)
    from apps.identity.models import RoleAssignment
    for role_id in RoleAssignment.objects.filter(user_id=staff.user_id, facility=facility,
            group__name="Doctor", revoked_at__isnull=True).order_by("pk").values_list("pk", flat=True):
        _share_lock(RoleAssignment, role_id)
    schedule.refresh_from_db()
    if (not schedule.is_active or schedule.facility_id != facility.pk
            or schedule.department.facility_id != facility.pk
            or schedule.practitioner_id != practitioner_id or not schedule.is_walk_in
            or not _runs_on(schedule, opening.day)):
        raise QueueError("This walk-in session is no longer available.")
    # Revalidate the practitioner and schedule after acquiring their locks.
    current = next_walk_in_session(practitioner_id, facility.pk, now=now, department_id=schedule.department_id)
    if current is None or current.schedule.pk != schedule.pk or current.day != opening.day:
        raise QueueError("This walk-in session is no longer available.")
    opening = current
    patient = queue_patients(scope, schedule.department).select_for_update().filter(
        pk=patient_id
    ).first()
    if patient is None:
        raise QueueError("Patient not found.")
    if patient.status == Patient.Status.DECEASED:
        raise QueueError("This patient is recorded as deceased and cannot get a ticket.")
    if patient.status != Patient.Status.ACTIVE:
        raise QueueError("Patient not found.")

    conflict = scheduling.visit_conflict(patient.pk, practitioner_id, opening.day)
    if conflict == "walk_in":
        raise QueueError("Patient already has a walk-in ticket with this doctor on this day.")
    if conflict == "appointment":
        raise QueueError("Patient already has an appointment with this doctor on this day.")

    same_day = opening.day == now.date()
    try:
        with transaction.atomic():
            ticket = WalkInTicket.objects.create(
                facility=schedule.facility, department=schedule.department,
                practitioner=schedule.practitioner, schedule=schedule, patient=patient,
                session_date=opening.day, session_start_at=opening.start_at, session_end_at=opening.end_at,
                room=schedule.room, token_number=opening.next_token_number,
                status=WalkInTicket.Status.WAITING if same_day else WalkInTicket.Status.ISSUED,
                arrived_at=now if same_day else None,
                priority_reason=priority_reason, approx_time=opening.approx_time(now),
                fee_npr=Decimal(settings.WALK_IN_FEE_NPR), payment_reference=payment_reference,
                public_code=_new_public_code(), created_by=actor,
            )
            audit_queue("walk_in.issued", ticket, request=request, actor_id=scope.actor_id, current=ticket.status)
            if same_day:
                _emr(lambda visit: emr.open_encounter(visit, now=now), ticket)
            return ticket
    except IntegrityError as error:                     # the database rules are the final guard
        raise QueueError("Could not issue the ticket just now. Please try again.") from error


# --- desk actions ---

def _locked(ticket_id):
    """Lock the ticket row so two desks can't change it at the same moment."""
    ticket = WalkInTicket.objects.select_for_update().get(pk=ticket_id)
    ticket._audit_previous_status = ticket.status
    return ticket


@transaction.atomic
def check_in(ticket_id, now=None, *, request=None):
    """The patient has arrived (decision 11): issued -> waiting, only on the ticket's day
    and before its session ends. Same-day tickets are already waiting."""
    now = timezone.localtime(now or timezone.now())
    ticket = _locked(ticket_id)
    if ticket.status == WalkInTicket.Status.WAITING:
        raise QueueError("This ticket is already checked in.")
    if ticket.status != WalkInTicket.Status.ISSUED:
        raise QueueError(f"Cannot check in a ticket that is '{ticket.status}'.")
    if ticket.session_date > now.date():
        raise QueueError(f"This ticket is for {ticket.session_date}. Check in on that day.")
    if now >= ticket.session_end_at:
        raise QueueError("This walk-in session is over, so the ticket can no longer be checked in.")
    ticket.status = WalkInTicket.Status.WAITING
    ticket.arrived_at = now
    previous = ticket._audit_previous_status
    ticket.save(update_fields=["status", "arrived_at"])
    audit_queue("walk_in.checked_in", ticket, request=request, previous=previous, current=ticket.status)
    _emr(lambda visit: emr.open_encounter(visit, now=now), ticket)
    return ticket


@transaction.atomic
def cancel(ticket_id, reason, now=None, *, request=None):
    """Cancel before the doctor calls the patient. The place opens up again,
    but the token number is not given to anyone else."""
    now = timezone.localtime(now or timezone.now())
    ticket = _locked(ticket_id)
    if ticket.status not in (WalkInTicket.Status.ISSUED, WalkInTicket.Status.WAITING):
        raise QueueError(f"Cannot cancel a ticket that is '{ticket.status}'.")
    ticket.status = WalkInTicket.Status.CANCELLED
    ticket.cancelled_at = now
    ticket.cancel_reason = reason
    previous = ticket._audit_previous_status
    ticket.save(update_fields=["status", "cancelled_at", "cancel_reason"])
    audit_queue("walk_in.cancelled", ticket, request=request, previous=previous, current=ticket.status)
    try:
        emr.cancel(walk_in_ticket_id=ticket.pk, reason=f"Walk-in ticket cancelled: {reason}", now=now)
    except emr.EncounterError as problem:
        raise QueueError(str(problem)) from problem
    return ticket


PRINTABLE = (WalkInTicket.Status.ISSUED, WalkInTicket.Status.WAITING)


def ticket_for_print(ticket):
    """Only a live ticket that is not yet with the doctor can be (re)printed."""
    if ticket.status not in PRINTABLE:
        raise QueueError(f"Cannot print a ticket that is '{ticket.status}'.")
    return ticket


# --- doctor's queue ---

NOW_SERVING = (WalkInTicket.Status.CALLED, WalkInTicket.Status.IN_CONSULTATION)


def call_order(queryset):
    """Order of calling (decision 12): earlier session first; then patients never sent
    back; then priority (elderly, disabled, pregnant); then token number."""
    return queryset.annotate(
        _no_priority=Case(When(priority_reason="", then=Value(1)), default=Value(0), output_field=IntegerField())
    ).order_by("session_start_at", "recall_count", "_no_priority", "token_number")


def doctor_day_tickets(practitioner_id, facility, day, *, scope):
    """One doctor's walk-in tickets for one day, inside the patient privacy boundary."""
    from rest_framework.exceptions import PermissionDenied
    if scope.facility_id != facility.pk:
        raise PermissionDenied("Queue is unavailable.")
    departments = []
    for department in scoped_departments(scope):
        try:
            doctor_authority(scope, practitioner_id, department)
        except PermissionDenied:
            continue
        departments.append(department.pk)
    return WalkInTicket.objects.filter(
        practitioner_id=practitioner_id, facility=facility, session_date=day,
        department_id__in=departments, schedule__facility=facility,
        schedule__department_id=F("department_id"), schedule__practitioner_id=F("practitioner_id"),
        patient__in=visible_patient_queryset(facility),
    ).select_related("patient")


def doctor_queue(practitioner_id, facility, now=None, *, scope):
    """Today's queue for the doctor's screen."""
    now = timezone.localtime(now or timezone.now())
    tickets = doctor_day_tickets(practitioner_id, facility, now.date(), scope=scope)
    counts = {s: 0 for s in WalkInTicket.Status.values}
    for value in tickets.values_list("status", flat=True):
        counts[value] += 1
    return {
        "date": now.date(),
        "now_serving": tickets.filter(status__in=NOW_SERVING).order_by("called_at").first(),
        "waiting": list(call_order(tickets.filter(status=WalkInTicket.Status.WAITING))),
        "counts": counts,
    }


@transaction.atomic
def call_next(practitioner_id, facility, now=None, *, scope, request=None):
    """Call the next arrived patient. Only one patient is with the doctor at a time:
    the current one must be started-and-finished or sent back first."""
    now = timezone.localtime(now or timezone.now())
    _lock_practitioner_queue(practitioner_id)
    # Authorize the actual ticket's department below, rather than the staff
    # profile's home department or an arbitrary facility department.
    from rest_framework.exceptions import PermissionDenied
    for department in scoped_departments(scope).order_by("pk"):
        try:
            doctor_authority(scope, practitioner_id, department)
        except PermissionDenied:
            continue
        break
    else:
        raise PermissionDenied("Queue is unavailable.")
    tickets = doctor_day_tickets(practitioner_id, facility, now.date(), scope=scope)
    current = tickets.filter(status__in=NOW_SERVING).first()
    if current is not None:
        raise QueueError(
            f"{current.token} is still {current.get_status_display().lower()}. "
            "Finish or send them back before calling the next patient."
        )
    ticket = call_order(tickets.filter(status=WalkInTicket.Status.WAITING)).first()
    if ticket is None:
        raise QueueError("No one is waiting.")
    doctor_authority(scope, practitioner_id, ticket.department, lock=True)
    Patient.objects.select_for_update().get(pk=ticket.patient_id)
    ticket = _locked(ticket.pk)
    _validate_doctor_ticket(ticket, scope, practitioner_id)
    ticket.status = WalkInTicket.Status.CALLED
    ticket.called_at = now
    previous = ticket._audit_previous_status
    ticket.save(update_fields=["status", "called_at"])
    audit_queue("walk_in.called", ticket, request=request, actor_id=scope.actor_id, previous=previous, current=ticket.status)
    return ticket


def _lock_practitioner_queue(practitioner_id):
    from apps.scheduling.services import _lock_practitioner
    _lock_practitioner(practitioner_id)
    _lock_doctor_tickets(practitioner_id)


def _validate_doctor_ticket(ticket, scope, practitioner_id):
    doctor_authority(scope, practitioner_id, ticket.department, lock=True)
    if (ticket.facility_id != scope.facility_id or ticket.practitioner_id != practitioner_id
        or not visible_patient_queryset(ticket.facility).filter(pk=ticket.patient_id).exists()
        or (ticket.schedule.facility_id, ticket.schedule.department_id, ticket.schedule.practitioner_id)
           != (ticket.facility_id, ticket.department_id, practitioner_id)):
        raise QueueError("Ticket is unavailable.")
    # Existing consultations can be completed after schedule expiry. New work
    # requires the original schedule to remain active and valid for its date.
    if ticket.status != WalkInTicket.Status.IN_CONSULTATION and (
        not ticket.schedule.is_active or not _runs_on(ticket.schedule, ticket.session_date)
    ):
        raise QueueError("The walk-in schedule is no longer eligible.")


def _doctors_ticket(ticket_id, practitioner_id, scope):
    _lock_practitioner_queue(practitioner_id)
    target = WalkInTicket.objects.select_related("department").filter(pk=ticket_id,
        practitioner_id=practitioner_id, facility_id=scope.facility_id).first()
    if target is None:
        raise QueueError("This ticket is in another doctor's queue.")
    doctor_authority(scope, practitioner_id, target.department, lock=True)
    Patient.objects.select_for_update().get(pk=target.patient_id)
    ticket = _locked(ticket_id)
    if ticket.practitioner_id != practitioner_id:     # views already hide others; belt and braces
        raise QueueError("This ticket is in another doctor's queue.")
    _validate_doctor_ticket(ticket, scope, practitioner_id)
    return ticket


@transaction.atomic
def start_consultation(ticket_id, practitioner_id, now=None, *, scope, request=None):
    """The called patient came in: called -> in consultation."""
    ticket = _doctors_ticket(ticket_id, practitioner_id, scope)
    if ticket.status != WalkInTicket.Status.CALLED:
        raise QueueError(f"Cannot start a consultation for a ticket that is '{ticket.status}'.")
    ticket.status = WalkInTicket.Status.IN_CONSULTATION
    ticket.consultation_started_at = timezone.localtime(now or timezone.now())
    previous = ticket._audit_previous_status
    ticket.save(update_fields=["status", "consultation_started_at"])
    audit_queue("walk_in.consultation_started", ticket, request=request, actor_id=scope.actor_id, previous=previous, current=ticket.status)
    _emr(lambda visit: emr.start_consultation(visit, now=ticket.consultation_started_at), ticket)
    return ticket


@transaction.atomic
def complete(ticket_id, practitioner_id, now=None, *, scope, request=None):
    """The doctor has finished: in consultation -> completed."""
    ticket = _doctors_ticket(ticket_id, practitioner_id, scope)
    if ticket.status != WalkInTicket.Status.IN_CONSULTATION:
        raise QueueError(f"Cannot complete a ticket that is '{ticket.status}'.")
    ticket.status = WalkInTicket.Status.COMPLETED
    ticket.completed_at = timezone.localtime(now or timezone.now())
    previous = ticket._audit_previous_status
    ticket.save(update_fields=["status", "completed_at"])
    audit_queue("walk_in.completed", ticket, request=request, actor_id=scope.actor_id, previous=previous, current=ticket.status)
    _emr(lambda visit: emr.complete(visit, now=ticket.completed_at), ticket)
    return ticket


@transaction.atomic
def send_back(ticket_id, practitioner_id, *, scope, request=None):
    """Called but not present: back to waiting, behind everyone not yet sent back."""
    ticket = _doctors_ticket(ticket_id, practitioner_id, scope)
    if ticket.status != WalkInTicket.Status.CALLED:
        raise QueueError(f"Only a called ticket can be sent back, not one that is '{ticket.status}'.")
    ticket.status = WalkInTicket.Status.WAITING
    ticket.recall_count += 1
    previous = ticket._audit_previous_status
    ticket.save(update_fields=["status", "recall_count"])
    audit_queue("walk_in.sent_back", ticket, request=request, actor_id=scope.actor_id, previous=previous, current=ticket.status)
    return ticket


# --- waiting-hall board ---

BOARD_NEXT_TOKENS = 5          # how many upcoming walk-in tokens each doctor's row shows
BOARD_REFRESH_SECONDS = 10     # the screen asks again this often


def new_board_code():
    return secrets.token_urlsafe(18)                   # 24 characters, impossible to guess


def _pick_room(sessions, now):
    """The room of the session running now, else the next one today, else the last one."""
    running = [s for s in sessions if s["start"] <= now < s["end"]]
    upcoming = [s for s in sessions if s["start"] > now]
    chosen = (running or upcoming or sessions[-1:])[0]
    return chosen["room"]


def board_data(board, now=None):
    """Everything one board shows: per doctor with a session today, who is being seen now
    and the next walk-in tokens. Tokens and slot times only; never names or UHIDs."""
    now = timezone.localtime(now or timezone.now())
    day = now.date()
    doctors = {}
    for schedule in scheduling.sessions_on(board.department_id, day, facility_id=board.facility_id):
        start, end = _bounds(schedule, day)
        row = doctors.setdefault(schedule.practitioner_id, {
            "doctor_name": schedule.practitioner.staff.full_name, "sessions": [],
            "now_serving": None, "next_walk_in": [], "walk_in_waiting": 0, "appointments_waiting": 0,
        })
        row["sessions"].append({"type": schedule.session_type, "start": start, "end": end, "room": schedule.room})

    tickets = WalkInTicket.objects.filter(
        facility_id=board.facility_id, department_id=board.department_id, session_date=day,
        status__in=[WalkInTicket.Status.WAITING, *NOW_SERVING],
    )
    for ticket in tickets.filter(status__in=NOW_SERVING).order_by("called_at"):
        if ticket.practitioner_id in doctors:
            doctors[ticket.practitioner_id]["now_serving"] = {"label": ticket.token, "kind": "walk_in"}
    for ticket in call_order(tickets.filter(status=WalkInTicket.Status.WAITING)):
        row = doctors.get(ticket.practitioner_id)
        if row is not None:
            row["walk_in_waiting"] += 1
            if len(row["next_walk_in"]) < BOARD_NEXT_TOKENS:
                row["next_walk_in"].append(ticket.token)

    for appt in scheduling.board_appointments(board.department_id, day, facility_id=board.facility_id):
        row = doctors.get(appt["practitioner_id"])
        if row is None:
            continue
        if appt["status"] == "in_consultation" and row["now_serving"] is None:
            label = "A " + timezone.localtime(appt["slot__start_at"]).strftime("%H:%M")
            row["now_serving"] = {"label": label, "kind": "appointment"}
        elif appt["status"] == "checked_in":
            row["appointments_waiting"] += 1

    rows = []
    for row in doctors.values():
        row["room"] = _pick_room(row.pop("sessions"), now)
        rows.append(row)
    return {
        "board": board.name, "facility": board.facility.name, "department": board.department.name,
        "generated_at": now, "refresh_seconds": BOARD_REFRESH_SECONDS, "doctors": rows,
    }


# --- ticket status for the patient, by the secret code on the slip  ---

STATUS_TEXT = {
    WalkInTicket.Status.ISSUED: "Please check in at the desk on the day of your visit.",
    WalkInTicket.Status.WAITING: "You are in the queue. Please stay near the waiting area.",
    WalkInTicket.Status.CALLED: "Your token has been called. Please go to the doctor's room now.",
    WalkInTicket.Status.IN_CONSULTATION: "You are with the doctor.",
    WalkInTicket.Status.COMPLETED: "Your visit is complete.",
    WalkInTicket.Status.CANCELLED: "This ticket was cancelled.",
    WalkInTicket.Status.NO_SHOW: "This ticket was marked as not attended.",
}


def ticket_status(ticket, now=None):
    """What the patient sees: their place in the line, the token being seen now and an
    estimated wait. Estimates only; the doctor calls in queue order."""
    now = timezone.localtime(now or timezone.now())
    same_day = WalkInTicket.objects.filter(
        facility_id=ticket.facility_id, department_id=ticket.department_id,
        practitioner_id=ticket.practitioner_id, session_date=ticket.session_date,
    )
    today = ticket.session_date == now.date()
    live = today and ticket.status in [WalkInTicket.Status.WAITING, *NOW_SERVING]
    serving = same_day.filter(status__in=NOW_SERVING).order_by("-called_at").first() if live else None
    ahead = None
    wait_minutes = None
    if today and ticket.status == WalkInTicket.Status.WAITING:
        line = list(call_order(same_day.filter(status=WalkInTicket.Status.WAITING)).values_list("pk", flat=True))
        # The ticket may have changed state after the public view loaded it.
        if ticket.pk in line:
            ahead = line.index(ticket.pk)
            minutes = ticket.schedule.slot_minutes
            before_start = max(0, int((ticket.session_start_at - now).total_seconds() // 60))
            wait_minutes = before_start + (ahead + (1 if serving else 0)) * minutes
    return {
        "ticket": ticket,
        "status_text": STATUS_TEXT[ticket.status],
        "now_serving": serving.token if serving else None,
        "people_ahead": ahead,
        "estimated_wait_minutes": wait_minutes,
        "checked_at": now,
    }

# --- nightly clean-up ---

NO_SHOW_FROM = [WalkInTicket.Status.ISSUED, WalkInTicket.Status.WAITING, WalkInTicket.Status.CALLED]


def mark_walk_in_no_shows(now=None):
    """a ticket still issued, waiting or called after its session day was
    never seen, so it becomes no-show. Run nightly (after midnight, Nepal time).
    In-consultation tickets are left alone: the doctor saw the patient and must
    complete the visit. Returns how many tickets were marked."""
    today = timezone.localtime(now or timezone.now()).date()
    with transaction.atomic():
        tickets = list(WalkInTicket.objects.select_for_update().filter(
            session_date__lt=today, status__in=NO_SHOW_FROM
        ).order_by("pk"))
        for ticket in tickets:
            previous = ticket.status
            ticket.status = WalkInTicket.Status.NO_SHOW
            ticket.save(update_fields=["status"])
            emr.cancel(walk_in_ticket_id=ticket.pk, reason="Walk-in no-show", now=now)
            audit_queue("walk_in.no_show", ticket, previous=previous, current=ticket.status)
        return len(tickets)
