"""Walk-in tickets.

A walk-in ticket is a token (W-001, W-002 ...) in one doctor's walk-in session on
one day. Walk-in sessions are DoctorSchedule rows with session_type="walk_in"
(scheduling module); they create no slots, so tickets are the only seats in them.
"""

from django.db import models
from django.db.models import Q

from apps.core.models import AuditedModel


class WalkInTicket(AuditedModel):
    class Status(models.TextChoices):
        ISSUED = "issued", "Issued (future day, not arrived yet)"
        WAITING = "waiting", "Waiting (arrived)"
        CALLED = "called", "Called by the doctor"
        IN_CONSULTATION = "in_consultation", "In consultation"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"
        NO_SHOW = "no_show", "No-show"

    class Priority(models.TextChoices):
        NONE = "", "None"
        ELDERLY = "elderly", "Elderly"
        DISABLED = "disabled", "Disabled"
        PREGNANT = "pregnant", "Pregnant"

    # These statuses hold the patient's one place with this doctor on this day.
    ACTIVE = ["issued", "waiting", "called", "in_consultation"]

    facility = models.ForeignKey("core.Facility", on_delete=models.PROTECT, related_name="+")
    department = models.ForeignKey("core.Department", on_delete=models.PROTECT, related_name="+")
    practitioner = models.ForeignKey(
        "identity.PractitionerProfile", on_delete=models.PROTECT, related_name="walk_in_tickets"
    )
    schedule = models.ForeignKey(
        "scheduling.DoctorSchedule", on_delete=models.PROTECT, related_name="walk_in_tickets",
        help_text="The walk-in session this ticket belongs to",
    )
    patient = models.ForeignKey("patients.Patient", on_delete=models.PROTECT, related_name="walk_in_tickets")

    session_date = models.DateField()
    # Copied from the schedule when issued, so later schedule edits don't change printed tickets.
    session_start_at = models.DateTimeField()
    session_end_at = models.DateTimeField()
    room = models.CharField(max_length=40, blank=True)

    token_number = models.PositiveSmallIntegerField(help_text="1 for W-001; counts per session per day")
    status = models.CharField(max_length=20, choices=Status.choices)
    priority_reason = models.CharField(max_length=10, choices=Priority.choices, blank=True, default="")
    approx_time = models.DateTimeField(help_text="Estimate only: the queue order is what counts")

    fee_npr = models.DecimalField(max_digits=14, decimal_places=2, help_text="Paid at the counter")
    payment_reference = models.CharField(max_length=60, blank=True, help_text="Counter receipt number, if any")
    public_code = models.CharField(
        max_length=24, unique=True, editable=False,
        help_text="Secret code for the ticket's QR / status link (used later)",
    )

    arrived_at = models.DateTimeField(null=True, blank=True)
    called_at = models.DateTimeField(null=True, blank=True, help_text="Last time the doctor called this token")
    consultation_started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    recall_count = models.PositiveSmallIntegerField(
        default=0, help_text="Times sent back to waiting (not present when called); goes behind others",
    )
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["session_date", "session_start_at", "token_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["schedule", "session_date", "token_number"],
                name="walkin_one_token_number_per_session_day",
                violation_error_message="This token number is already used in this session.",
            ),
            models.UniqueConstraint(
                fields=["patient", "practitioner", "session_date"],
                condition=Q(status__in=["issued", "waiting", "called", "in_consultation"]),
                name="walkin_one_active_ticket_per_patient_doctor_day",
                violation_error_message="Patient already has a walk-in ticket with this doctor on this day.",
            ),
            models.CheckConstraint(condition=Q(token_number__gte=1), name="walkin_token_number_positive"),
            models.CheckConstraint(condition=Q(fee_npr__gte=0), name="walkin_fee_not_negative"),
        ]
        indexes = [models.Index(fields=["practitioner", "session_date", "status"])]

    @property
    def token(self):
        return f"W-{self.token_number:03d}"

    def __str__(self):
        return f"{self.token} {self.session_date} ({self.status})"


class DisplayBoard(AuditedModel):
    """A TV screen in a department's waiting hall (step 5). It opens a public page by
    its secret code, with no login, so it only ever shows tokens and doctors, never patients."""

    facility = models.ForeignKey("core.Facility", on_delete=models.PROTECT, related_name="+")
    department = models.ForeignKey("core.Department", on_delete=models.PROTECT, related_name="+")
    name = models.CharField(max_length=80, help_text="e.g. OPD hall, ground floor")
    code = models.CharField(max_length=40, unique=True, editable=False, help_text="Secret part of the board link")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["department__name", "name"]
        constraints = [
            models.UniqueConstraint(fields=["department", "name"], name="board_name_unique_per_department"),
        ]

    def __str__(self):
        return f"{self.name} ({self.department})"