"""OPD and EMR records.

An encounter is one visit: a folder that every note, vital sign, diagnosis,
prescription and order of that visit belongs to (report page 28, "encounter-centred").
Step 1 builds the folder itself; the things inside it come in later steps.

An OPD encounter is opened by the visit it comes from: an appointment at check-in, or
a walk-in ticket when the patient arrives. The source modules call apps.emr.services;
this module never reads their tables (ADR-001).
"""

from django.db import models
from django.db.models import Q

from apps.core.models import AuditedModel


class Encounter(AuditedModel):
    class Type(models.TextChoices):
        OPD = "OP", "Outpatient (OPD)"
        # Emergency ("ER") and inpatient ("IP") come in phase 2.

    class Status(models.TextChoices):
        OPEN = "open", "Open (patient arrived)"
        IN_CONSULTATION = "in_consultation", "In consultation"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    # Statuses in which notes, vitals and orders may still be added.
    ACTIVE = ["open", "in_consultation"]

    facility = models.ForeignKey("core.Facility", on_delete=models.PROTECT, related_name="+")
    department = models.ForeignKey("core.Department", on_delete=models.PROTECT, related_name="+")
    patient = models.ForeignKey("patients.Patient", on_delete=models.PROTECT, related_name="encounters")
    practitioner = models.ForeignKey(
        "identity.PractitionerProfile", on_delete=models.PROTECT, related_name="encounters"
    )

    # Where the visit came from: an appointment or a walk-in ticket (never both).
    # draws Appointment -> Encounter but shows no column; these fill that gap.
    appointment = models.ForeignKey(
        "scheduling.Appointment", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    walk_in_ticket = models.ForeignKey(
        "queue.WalkInTicket", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    encounter_type = models.CharField(max_length=2, choices=Type.choices, default=Type.OPD)
    number = models.CharField(max_length=20, editable=False, help_text="e.g. OP-2083-0001234")
    bs_year = models.PositiveSmallIntegerField(editable=False, help_text="BS year in the number")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)

    opened_at = models.DateTimeField()
    consultation_started_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-opened_at", "-pk"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "number"], name="emr_encounter_number_unique"),
            # One encounter per appointment and per walk-in ticket.
            models.UniqueConstraint(
                fields=["appointment"], condition=Q(appointment__isnull=False),
                name="emr_encounter_one_per_appointment",
            ),
            models.UniqueConstraint(
                fields=["walk_in_ticket"], condition=Q(walk_in_ticket__isnull=False),
                name="emr_encounter_one_per_walk_in_ticket",
            ),
            models.CheckConstraint(
                condition=Q(appointment__isnull=True) | Q(walk_in_ticket__isnull=True),
                name="emr_encounter_single_source",
            ),
            models.CheckConstraint(
                condition=Q(status="cancelled") | Q(cancelled_at__isnull=True),
                name="emr_encounter_cancelled_at_only_when_cancelled",
            ),
        ]
        indexes = [
            models.Index(fields=["patient", "-opened_at"], name="emr_enc_patient_opened"),
            models.Index(fields=["practitioner", "status"], name="emr_enc_doctor_status"),
        ]

    def __str__(self):
        return f"{self.number} ({self.status})"

    @property
    def is_active(self):
        return self.status in self.ACTIVE