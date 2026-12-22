"""Read-only lookups that other modules (e.g. the patient portal) may call,
so they don't query scheduling's tables themselves."""

from django.db.models import Q
from django.utils import timezone

from apps.identity.models import PractitionerProfile, StaffProfile

from .models import Appointment, DoctorSchedule


def bookable_doctors(today=None):
    """Active doctors who have an active appointment schedule still valid today or later
    (walk-in-only doctors are not bookable online)."""
    today = today or timezone.localdate()
    with_schedule = (
        DoctorSchedule.objects.filter(is_active=True, session_type=DoctorSchedule.SessionType.APPOINTMENT)
        .filter(Q(valid_to__isnull=True) | Q(valid_to__gte=today))
        .values("practitioner_id")
    )
    return (
        PractitionerProfile.objects.filter(pk__in=with_schedule, staff__status=StaffProfile.Status.ACTIVE)
        .select_related("staff", "staff__department")
        .order_by("staff__full_name")
    )


def appointments_for_patient(patient_id):
    """All of one patient's appointments, newest slot first."""
    return (
        Appointment.objects.filter(patient_id=patient_id)
        .select_related("slot", "slot__department", "practitioner__staff")
        .order_by("-slot__start_at")
    )


def appointment_for_patient(patient_id, appointment_id):
    """One appointment, only if it belongs to this patient; otherwise None."""
    return appointments_for_patient(patient_id).filter(pk=appointment_id).first()