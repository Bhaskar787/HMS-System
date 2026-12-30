"""Calls to the hospital: who rang, why, what was agreed, and who rings back when.

No clinical content belongs here. An appointment made during a call is an ordinary
scheduling.Appointment; the enquiry only points to it.
"""
from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.emergency.models import AppendOnlyRecord, EmergencyRecord as FacilityRecord


class Enquiry(FacilityRecord):
    class Status(models.TextChoices):
        OPEN = "open", "To call back"
        CLOSED = "closed", "Closed"

    class Relation(models.TextChoices):
        SELF = "self", "The patient"
        RELATIVE = "relative", "Relative or friend"
        OTHER = "other", "Someone else"

    class Purpose(models.TextChoices):
        APPOINTMENT = "appointment", "Appointment"
        DOCTOR_TIMES = "doctor_times", "Doctor times"
        SERVICES = "services", "Services and prices"
        REPORT_READY = "report_ready", "Whether a report is ready"
        COMPLAINT = "complaint", "Complaint"
        OTHER = "other", "Other"

    class Outcome(models.TextChoices):
        ANSWERED = "answered", "Question answered"
        BOOKED = "booked", "Appointment booked"
        PASSED_ON = "passed_on", "Passed to another department"
        NOT_REACHED = "not_reached", "Could not reach the caller"
        NOT_NEEDED = "not_needed", "No longer needed"

    number = models.CharField(max_length=24)
    status = models.CharField(max_length=6, choices=Status, default=Status.OPEN)
    caller_name = models.CharField(max_length=120)
    caller_phone = models.CharField(max_length=20, blank=True)
    relation = models.CharField(max_length=8, choices=Relation, default=Relation.SELF)
    purpose = models.CharField(max_length=12, choices=Purpose)
    notes = models.CharField(max_length=500, blank=True, help_text="What the caller asked. No clinical details.")
    patient = models.ForeignKey("patients.Patient", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    assigned_to = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    follow_up_on = models.DateField(null=True, blank=True)
    outcome = models.CharField(max_length=11, choices=Outcome, blank=True)
    appointment = models.OneToOneField("scheduling.Appointment", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    closed_at = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        verbose_name_plural = "enquiries"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "number"], name="enquiry_number_unique"),
            models.CheckConstraint(
                condition=(Q(status="open", outcome="", closed_at__isnull=True, follow_up_on__isnull=False) & ~Q(caller_phone=""))
                | (Q(status="closed", closed_at__isnull=False, follow_up_on__isnull=True) & ~Q(outcome="")),
                name="enquiry_open_has_call_back"),
            models.CheckConstraint(
                condition=Q(outcome="booked", appointment__isnull=False, patient__isnull=False)
                | (~Q(outcome="booked") & Q(appointment__isnull=True)),
                name="enquiry_booked_has_appointment"),
        ]
        indexes = [models.Index(fields=["facility", "status", "follow_up_on"], name="enquiry_call_back_idx")]


class EnquiryEvent(AppendOnlyRecord):
    """What happened to the enquiry, in order. `created_by` is who did it."""

    class Kind(models.TextChoices):
        LOGGED = "logged", "Call logged"
        REACHED = "reached", "Called back and spoke"
        NO_ANSWER = "no_answer", "Called back, no answer"
        ASSIGNED = "assigned", "Assigned"
        LINKED = "linked", "Linked to a patient"
        BOOKED = "booked", "Appointment booked"

    enquiry = models.ForeignKey(Enquiry, on_delete=models.PROTECT, related_name="events")
    kind = models.CharField(max_length=9, choices=Kind)
    note = models.CharField(max_length=500, blank=True)
    assigned_to = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    follow_up_on = models.DateField(null=True, blank=True)
    outcome = models.CharField(max_length=11, choices=Enquiry.Outcome, blank=True)

    class Meta:
        ordering = ["created_at", "pk"]
