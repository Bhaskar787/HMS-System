"""Every rule for enquiries. An enquiry is either closed with an outcome or has a day to call back."""
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import APIException, ValidationError

from apps.core.audit import record_security_event
from apps.core.services import next_number
from apps.patients.models import Patient
from apps.scheduling import services as scheduling

from .models import Enquiry, EnquiryEvent
from .selectors import call_takers

Kind, Outcome, Status = EnquiryEvent.Kind, Enquiry.Outcome, Enquiry.Status


class EnquiryConflict(APIException):
    status_code = 409
    default_detail = "Someone else changed this enquiry. Reload it and try again."


def _record(request, enquiry, kind, note=""):
    EnquiryEvent.objects.create(
        enquiry=enquiry, facility=enquiry.facility, kind=kind, note=note, assigned_to=enquiry.assigned_to,
        follow_up_on=enquiry.follow_up_on, outcome=enquiry.outcome, created_by=request.user, updated_by=request.user)
    record_security_event(request=request, actor=request.user, facility=enquiry.facility,
                          action=f"call_centre.{kind}", result="success", resource_type="enquiry",
                          resource_id=enquiry.pk, metadata={"status": enquiry.status, "version": enquiry.version})


def _locked(facility, enquiry_id, expected_version):
    enquiry = Enquiry.objects.select_for_update(of=("self",)).get(pk=enquiry_id, facility=facility)
    if enquiry.version != expected_version:
        raise EnquiryConflict()
    if enquiry.status != Status.OPEN:
        raise EnquiryConflict("This enquiry is closed. Log a new call instead.")
    return enquiry


def _save(request, enquiry, kind, note=""):
    enquiry.version += 1
    enquiry.updated_by = request.user
    enquiry.save()
    _record(request, enquiry, kind, note)
    return enquiry


def _decide(enquiry, *, outcome, follow_up_on):
    """Close it, or set the day of the next call. Never neither, never both."""
    if bool(outcome) == bool(follow_up_on):
        raise ValidationError("Choose an outcome, or a day to call back.")
    if outcome == Outcome.BOOKED:
        raise ValidationError("Book the appointment from this enquiry; it then closes by itself.")
    if follow_up_on and follow_up_on < timezone.localdate():
        raise ValidationError("The call-back day cannot be in the past.")
    if follow_up_on and not enquiry.caller_phone:
        raise ValidationError("A phone number is needed to call back.")
    enquiry.outcome, enquiry.follow_up_on = outcome, follow_up_on
    if outcome:
        enquiry.status, enquiry.closed_at = Status.CLOSED, timezone.now()


def _patient(facility, patient_id):
    """Lock the record, so it cannot be merged away while the call is being linked."""
    patient = Patient.objects.select_for_update().filter(
        pk=patient_id, registered_facility=facility, is_restricted=False).first()
    if patient is None or patient.status == Patient.Status.MERGED:
        raise ValidationError("Patient not found.")
    return patient


def _taker(facility, user_id):
    if user_id is None:
        return None
    user = call_takers(facility).filter(pk=user_id).first()
    if user is None:
        raise ValidationError("Choose someone who works on calls.")
    return user


@transaction.atomic
def log(request, facility, *, outcome="", follow_up_on=None, patient_id=None, assigned_to_id=None, **details):
    enquiry = Enquiry(facility=facility, patient=_patient(facility, patient_id) if patient_id else None,
                      assigned_to=_taker(facility, assigned_to_id), created_by=request.user, updated_by=request.user,
                      **details)
    _decide(enquiry, outcome=outcome, follow_up_on=follow_up_on)
    year = timezone.localdate().year
    enquiry.number = f"ENQ-{year}-{next_number(scope=facility.code, series_type=f'ENQ-{year}'):06d}"
    enquiry.save()
    _record(request, enquiry, Kind.LOGGED)
    return enquiry


@transaction.atomic
def record_call(request, facility, enquiry_id, expected_version, *, reached, note="", outcome="", follow_up_on=None):
    enquiry = _locked(facility, enquiry_id, expected_version)
    if not reached and outcome not in ("", Outcome.NOT_REACHED):
        raise ValidationError("If nobody answered, choose another day or close it as not reached.")
    if reached and outcome == Outcome.NOT_REACHED:
        raise ValidationError("You spoke to the caller, so choose another outcome.")
    _decide(enquiry, outcome=outcome, follow_up_on=follow_up_on)
    return _save(request, enquiry, Kind.REACHED if reached else Kind.NO_ANSWER, note)


@transaction.atomic
def assign(request, facility, enquiry_id, expected_version, *, assigned_to_id):
    enquiry = _locked(facility, enquiry_id, expected_version)
    enquiry.assigned_to = _taker(facility, assigned_to_id)
    return _save(request, enquiry, Kind.ASSIGNED)


@transaction.atomic
def link(request, facility, enquiry_id, expected_version, *, patient_id):
    enquiry = _locked(facility, enquiry_id, expected_version)
    enquiry.patient = _patient(facility, patient_id)
    return _save(request, enquiry, Kind.LINKED)


@transaction.atomic
def book(request, facility, enquiry_id, expected_version, *, slot_id, scope):
    """The slot is locked and checked by scheduling exactly as at the front desk."""
    enquiry = Enquiry.objects.select_for_update(of=("self",)).get(pk=enquiry_id, facility=facility)
    if (enquiry.outcome == Outcome.BOOKED and enquiry.updated_by_id == request.user.pk
            and enquiry.version == expected_version + 1 and enquiry.appointment.slot_id == slot_id):
        return enquiry  # The same click sent twice.
    enquiry = _locked(facility, enquiry_id, expected_version)
    if enquiry.patient_id is None:
        raise ValidationError("Link the call to a patient before booking.")
    try:
        enquiry.appointment = scheduling.book(enquiry.patient_id, slot_id, "phone", scope=scope)
    except scheduling.BookingError as error:
        raise EnquiryConflict(str(error)) from error
    enquiry.outcome, enquiry.follow_up_on = Outcome.BOOKED, None
    enquiry.status, enquiry.closed_at = Status.CLOSED, timezone.now()
    return _save(request, enquiry, Kind.BOOKED)
