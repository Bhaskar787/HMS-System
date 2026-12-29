"""Walk-in ticket rules. Views only translate HTTP; every rule lives here."""

import datetime as dt
import secrets
from dataclasses import dataclass
from decimal import Decimal

from django.conf import settings
from django.db import IntegrityError, connection, transaction
from django.db.models import Case, IntegerField, Max, Value, When
from django.utils import timezone

from apps.emr import services as emr

from apps.patients.models import Patient
from apps.patients.selectors import visible_patient_queryset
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


def next_walk_in_session(practitioner_id, facility_id, now=None):
    """The doctor's first walk-in session, from now up to 7 days ahead, that is
    before its cut-off and not full. None if there is no such session."""
    now = timezone.localtime(now or timezone.now())
    today = now.date()
    last_day = today + dt.timedelta(days=LOOKAHEAD_DAYS)
    sessions = list(scheduling.walk_in_sessions(practitioner_id, facility_id, today, last_day))

    for offset in range(LOOKAHEAD_DAYS + 1):
        day = today + dt.timedelta(days=offset)
        for schedule in sessions:                       # already in start-time order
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


def _new_public_code():
    return secrets.token_urlsafe(9)                    # 12 characters, hard to guess


@transaction.atomic
def issue_ticket(patient_id, practitioner_id, facility, issued_by=None, priority_reason="",
                 payment_reference="", now=None):
    """Give a walk-in patient the next token in the doctor's next open walk-in session."""
    now = timezone.localtime(now or timezone.now())

    patient = visible_patient_queryset(facility).filter(pk=patient_id).first()
    if patient is None:
        raise QueueError("Patient not found.")
    if patient.status == Patient.Status.DECEASED:
        raise QueueError("This patient is recorded as deceased and cannot get a ticket.")
    if priority_reason not in WalkInTicket.Priority.values:
        raise QueueError("Unknown priority reason.")

    _lock_doctor_tickets(practitioner_id)
    opening = next_walk_in_session(practitioner_id, facility.pk, now=now)
    if opening is None:
        raise QueueError(
            f"This doctor has no walk-in session with tickets left in the next {LOOKAHEAD_DAYS} days."
        )

    # one place per patient, per doctor, per day.
    if WalkInTicket.objects.filter(
        patient=patient, practitioner_id=practitioner_id, session_date=opening.day,
        status__in=WalkInTicket.ACTIVE,
    ).exists():
        raise QueueError("Patient already has a walk-in ticket with this doctor on this day.")
    if scheduling.has_active_appointment(patient.pk, practitioner_id, opening.day):
        raise QueueError("Patient already has an appointment with this doctor on this day.")

    same_day = opening.day == now.date()
    schedule = opening.schedule
    try:
        with transaction.atomic():
            ticket = WalkInTicket.objects.create(
                facility=schedule.facility, department=schedule.department,
                practitioner=schedule.practitioner, schedule=schedule, patient=patient,
                session_date=opening.day, session_start_at=opening.start_at, session_end_at=opening.end_at,
                room=schedule.room, token_number=opening.next_token_number,
                # same-day tickets are arrived at once; future-day ones check in later.
                status=WalkInTicket.Status.WAITING if same_day else WalkInTicket.Status.ISSUED,
                arrived_at=now if same_day else None,
                priority_reason=priority_reason, approx_time=opening.approx_time(now),
                fee_npr=Decimal(settings.WALK_IN_FEE_NPR), payment_reference=payment_reference,
                public_code=_new_public_code(), created_by=issued_by,
            )
            if same_day:                        # arrived now: open the visit folder
                _emr(lambda visit: emr.open_encounter(visit, now=now), ticket)
            return ticket
        
    except IntegrityError as error:                     # the database rules are the final guard
        raise QueueError("Could not issue the ticket just now. Please try again.") from error


# --- desk actions ---

def _locked(ticket_id):
    """Lock the ticket row so two desks can't change it at the same moment."""
    return WalkInTicket.objects.select_for_update().get(pk=ticket_id)


@transaction.atomic
def check_in(ticket_id, now=None):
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
    ticket.save(update_fields=["status", "arrived_at"])
    _emr(lambda visit: emr.open_encounter(visit, now=now), ticket)
    return ticket


@transaction.atomic
def cancel(ticket_id, reason, now=None):
    """Cancel before the doctor calls the patient. The place opens up again,
    but the token number is not given to anyone else."""
    now = timezone.localtime(now or timezone.now())
    ticket = _locked(ticket_id)
    if ticket.status not in (WalkInTicket.Status.ISSUED, WalkInTicket.Status.WAITING):
        raise QueueError(f"Cannot cancel a ticket that is '{ticket.status}'.")
    ticket.status = WalkInTicket.Status.CANCELLED
    ticket.cancelled_at = now
    ticket.cancel_reason = reason
    ticket.save(update_fields=["status", "cancelled_at", "cancel_reason"])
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


def doctor_day_tickets(practitioner_id, facility, day):
    """One doctor's walk-in tickets for one day, inside the patient privacy boundary."""
    return WalkInTicket.objects.filter(
        practitioner_id=practitioner_id, facility=facility, session_date=day,
        patient__in=visible_patient_queryset(facility),
    ).select_related("patient")


def doctor_queue(practitioner_id, facility, now=None):
    """Today's queue for the doctor's screen."""
    now = timezone.localtime(now or timezone.now())
    tickets = doctor_day_tickets(practitioner_id, facility, now.date())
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
def call_next(practitioner_id, facility, now=None):
    """Call the next arrived patient. Only one patient is with the doctor at a time:
    the current one must be started-and-finished or sent back first."""
    now = timezone.localtime(now or timezone.now())
    _lock_doctor_tickets(practitioner_id)            # two open screens can't call two patients
    tickets = doctor_day_tickets(practitioner_id, facility, now.date())
    current = tickets.filter(status__in=NOW_SERVING).first()
    if current is not None:
        raise QueueError(
            f"{current.token} is still {current.get_status_display().lower()}. "
            "Finish or send them back before calling the next patient."
        )
    ticket = call_order(tickets.filter(status=WalkInTicket.Status.WAITING)).first()
    if ticket is None:
        raise QueueError("No one is waiting.")
    ticket = _locked(ticket.pk)
    ticket.status = WalkInTicket.Status.CALLED
    ticket.called_at = now
    ticket.save(update_fields=["status", "called_at"])
    return ticket


def _doctors_ticket(ticket_id, practitioner_id):
    ticket = _locked(ticket_id)
    if ticket.practitioner_id != practitioner_id:     # views already hide others; belt and braces
        raise QueueError("This ticket is in another doctor's queue.")
    return ticket


@transaction.atomic
def start_consultation(ticket_id, practitioner_id, now=None):
    """The called patient came in: called -> in consultation."""
    ticket = _doctors_ticket(ticket_id, practitioner_id)
    if ticket.status != WalkInTicket.Status.CALLED:
        raise QueueError(f"Cannot start a consultation for a ticket that is '{ticket.status}'.")
    ticket.status = WalkInTicket.Status.IN_CONSULTATION
    ticket.consultation_started_at = timezone.localtime(now or timezone.now())
    ticket.save(update_fields=["status", "consultation_started_at"])
    _emr(lambda visit: emr.start_consultation(visit, now=ticket.consultation_started_at), ticket)
    return ticket


@transaction.atomic
def complete(ticket_id, practitioner_id, now=None):
    """The doctor has finished: in consultation -> completed."""
    ticket = _doctors_ticket(ticket_id, practitioner_id)
    if ticket.status != WalkInTicket.Status.IN_CONSULTATION:
        raise QueueError(f"Cannot complete a ticket that is '{ticket.status}'.")
    ticket.status = WalkInTicket.Status.COMPLETED
    ticket.completed_at = timezone.localtime(now or timezone.now())
    ticket.save(update_fields=["status", "completed_at"])
    _emr(lambda visit: emr.complete(visit, now=ticket.completed_at), ticket)
    return ticket


@transaction.atomic
def send_back(ticket_id, practitioner_id):
    """Called but not present: back to waiting, behind everyone not yet sent back."""
    ticket = _doctors_ticket(ticket_id, practitioner_id)
    if ticket.status != WalkInTicket.Status.CALLED:
        raise QueueError(f"Only a called ticket can be sent back, not one that is '{ticket.status}'.")
    ticket.status = WalkInTicket.Status.WAITING
    ticket.recall_count += 1
    ticket.save(update_fields=["status", "recall_count"])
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
    for schedule in scheduling.sessions_on(board.department_id, day):
        start, end = _bounds(schedule, day)
        row = doctors.setdefault(schedule.practitioner_id, {
            "doctor_name": schedule.practitioner.staff.full_name, "sessions": [],
            "now_serving": None, "next_walk_in": [], "walk_in_waiting": 0, "appointments_waiting": 0,
        })
        row["sessions"].append({"type": schedule.session_type, "start": start, "end": end, "room": schedule.room})

    tickets = WalkInTicket.objects.filter(
        department_id=board.department_id, session_date=day,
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

    for appt in scheduling.board_appointments(board.department_id, day):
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
        practitioner_id=ticket.practitioner_id, session_date=ticket.session_date,
    )
    serving = same_day.filter(status__in=NOW_SERVING).order_by("-called_at").first()
    ahead = None
    wait_minutes = None
    if ticket.status == WalkInTicket.Status.WAITING:
        line = list(call_order(same_day.filter(status=WalkInTicket.Status.WAITING)).values_list("pk", flat=True))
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
    stale = WalkInTicket.objects.select_for_update().filter(session_date__lt=today, status__in=NO_SHOW_FROM)
    ids = list(stale.values_list("pk", flat=True))
    marked = WalkInTicket.objects.filter(pk__in=ids).update(status=WalkInTicket.Status.NO_SHOW)
    emr.cancel_open_for_walk_in_tickets(ids, "Walk-in no-show", now=now)
    return marked