"""Operating theatre records, from booking to the return to the ward.

An Operation belongs to a patient. When the patient is admitted it is linked to that
admission as they enter the theatre; the ward bed stays theirs. What happens in the theatre
is append-only: a wrong entry is fixed by another one that corrects it.
"""
from django.db import models
from django.db.models import F, Q

from apps.emergency.models import AppendOnlyRecord, EmergencyRecord as FacilityRecord
from apps.ipd.models import filled


# ---------------------------------------------------------------- setup

class TheatreChargeRule(AppendOnlyRecord):
    """How theatre time becomes a quantity: started blocks of this many minutes, from entering
    to leaving. The hospital chooses; a change applies to later bookings only."""

    block_minutes = models.PositiveSmallIntegerField()

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.CheckConstraint(
            condition=Q(block_minutes__gte=1, block_minutes__lte=480), name="ot_rule_block_range")]


class Theatre(FacilityRecord):
    code = models.CharField(max_length=20)
    name = models.CharField(max_length=100)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "code"], name="ot_theatre_code_unique"),
            models.CheckConstraint(condition=filled("code") & filled("name"), name="ot_theatre_named"),
        ]


class Procedure(FacilityRecord):
    """An operation the hospital performs. The code becomes the charge code."""

    code = models.CharField(max_length=20)
    name = models.CharField(max_length=200)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "code"], name="ot_procedure_code_unique"),
            models.CheckConstraint(condition=filled("code") & filled("name"), name="ot_procedure_named"),
        ]


class Stage(models.TextChoices):
    PRE_OP = "pre_op", "Before the patient leaves for the theatre"
    SIGN_IN = "sign_in", "Sign-in, before anaesthesia"
    TIME_OUT = "time_out", "Time-out, before the first cut"
    SIGN_OUT = "sign_out", "Sign-out, before the patient leaves the theatre"


class ChecklistLine(FacilityRecord):
    """One line of the hospital's own checklists. None is shipped."""

    stage = models.CharField(max_length=8, choices=Stage.choices)
    label = models.CharField(max_length=200)
    is_required = models.BooleanField(default=True, help_text="A required line cannot be answered no.")
    is_active = models.BooleanField(default=True)
    position = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["position", "created_at"]
        constraints = [models.CheckConstraint(condition=filled("label"), name="ot_checklist_line_named")]


# ---------------------------------------------------------------- the operation

class Operation(FacilityRecord):
    class Status(models.TextChoices):
        BOOKED = "booked", "Booked"
        POSTPONED = "postponed", "Postponed, no new time yet"
        SIGNED_IN = "signed_in", "In theatre, signed in"
        OPERATING = "operating", "Operation under way"
        SIGNED_OUT = "signed_out", "In theatre, signed out"
        RECOVERY = "recovery", "In recovery"
        COMPLETED = "completed", "Left the theatre department"
        CANCELLED = "cancelled", "Cancelled"

    class Urgency(models.TextChoices):
        ELECTIVE = "elective", "Planned"
        EMERGENCY = "emergency", "Emergency"

    class Side(models.TextChoices):
        LEFT = "left", "Left"
        RIGHT = "right", "Right"
        BOTH = "both", "Both sides"
        NONE = "none", "No side applies"

    class Anaesthesia(models.TextChoices):
        GENERAL = "general", "General"
        REGIONAL = "regional", "Spinal, epidural or block"
        SEDATION = "sedation", "Sedation"
        LOCAL = "local", "Local, by the surgeon"

    IN_THEATRE = (Status.SIGNED_IN, Status.OPERATING, Status.SIGNED_OUT)
    WAITING = (Status.BOOKED, Status.POSTPONED)
    CLOSED = (Status.COMPLETED, Status.CANCELLED)

    number = models.CharField(max_length=20, editable=False, help_text="e.g. OT-2083-0000012")
    patient = models.ForeignKey("patients.Patient", on_delete=models.PROTECT, related_name="operations")
    admission = models.ForeignKey(
        "ipd.Admission", null=True, blank=True, on_delete=models.PROTECT, related_name="operations",
        help_text="The admission the patient came to the theatre from.")
    department = models.ForeignKey("core.Department", on_delete=models.PROTECT, related_name="+")
    procedure = models.ForeignKey(Procedure, on_delete=models.PROTECT, related_name="+")
    side = models.CharField(max_length=5, choices=Side.choices)
    details = models.CharField(max_length=500, blank=True, help_text="Anything the team must know beforehand.")
    urgency = models.CharField(max_length=9, choices=Urgency.choices)
    anaesthesia = models.CharField(max_length=8, choices=Anaesthesia.choices)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.BOOKED)
    theatre = models.ForeignKey(Theatre, on_delete=models.PROTECT, related_name="operations")
    surgeon = models.ForeignKey("identity.PractitionerProfile", on_delete=models.PROTECT, related_name="+")
    anaesthetist = models.ForeignKey(
        "identity.PractitionerProfile", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    starts_at = models.DateTimeField(null=True, blank=True)
    ends_at = models.DateTimeField(null=True, blank=True)
    # Raised by every change of time or team: the pre-op checklist is then done again.
    booking_version = models.PositiveIntegerField(default=1)
    charge_rule = models.ForeignKey(TheatreChargeRule, on_delete=models.PROTECT, related_name="+")
    entered_at = models.DateTimeField(null=True, blank=True)
    left_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["starts_at", "created_at"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "number"], name="ot_operation_number_unique"),
            models.UniqueConstraint(
                fields=["theatre"], condition=Q(status__in=("signed_in", "operating", "signed_out")),
                name="ot_theatre_one_patient"),
            models.UniqueConstraint(
                fields=["patient"], condition=Q(status__in=("signed_in", "operating", "signed_out", "recovery")),
                name="ot_patient_one_theatre"),
            models.CheckConstraint(
                condition=Q(anaesthetist__isnull=True) | ~Q(anaesthetist=F("surgeon")), name="ot_surgeon_not_anaesthetist"),
            models.CheckConstraint(
                condition=Q(anaesthesia="local") | Q(anaesthetist__isnull=False), name="ot_anaesthesia_has_anaesthetist"),
            models.CheckConstraint(
                condition=Q(starts_at__isnull=False, ends_at__gt=F("starts_at"))
                | Q(status__in=("postponed", "cancelled"), starts_at__isnull=True, ends_at__isnull=True),
                name="ot_booking_has_a_time"),
            models.CheckConstraint(
                condition=~Q(status="postponed") | Q(starts_at__isnull=True), name="ot_postponed_has_no_time"),
            models.CheckConstraint(
                condition=(Q(status__in=("booked", "postponed", "cancelled")) | Q(entered_at__isnull=False))
                & (~Q(status__in=("booked", "postponed")) | Q(entered_at__isnull=True)), name="ot_entered_matches_status"),
            models.CheckConstraint(
                condition=Q(status__in=("recovery", "completed"), left_at__gte=F("entered_at"))
                | (~Q(status__in=("recovery", "completed")) & Q(left_at__isnull=True)), name="ot_left_matches_status"),
            models.CheckConstraint(
                condition=Q(status__in=("completed", "cancelled"), closed_at__isnull=False)
                | (~Q(status__in=("completed", "cancelled")) & Q(closed_at__isnull=True)), name="ot_closed_has_time"),
            models.CheckConstraint(
                condition=(Q(status="cancelled") & filled("cancel_reason")) | (~Q(status="cancelled") & Q(cancel_reason="")),
                name="ot_cancel_has_reason"),
        ]
        indexes = [models.Index(fields=["facility", "status", "starts_at"], name="ot_operation_list_idx")]


class BookingChange(AppendOnlyRecord):
    """Every time, theatre and team the operation has had. The first row is the booking."""

    operation = models.ForeignKey(Operation, on_delete=models.PROTECT, related_name="booking_history")
    theatre = models.ForeignKey(Theatre, on_delete=models.PROTECT, related_name="+")
    surgeon = models.ForeignKey("identity.PractitionerProfile", on_delete=models.PROTECT, related_name="+")
    anaesthetist = models.ForeignKey(
        "identity.PractitionerProfile", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    starts_at = models.DateTimeField(null=True, blank=True)
    ends_at = models.DateTimeField(null=True, blank=True)
    anaesthesia = models.CharField(max_length=8, choices=Operation.Anaesthesia.choices)
    reason = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-created_at"]


class OperationConsent(AppendOnlyRecord):
    """The newest row counts."""

    class Kind(models.TextChoices):
        GIVEN = "given", "Consent given"
        EMERGENCY = "emergency", "Emergency, consent could not be taken"
        REFUSED = "refused", "Refused or withdrawn"

    operation = models.ForeignKey(Operation, on_delete=models.PROTECT, related_name="consents")
    kind = models.CharField(max_length=9, choices=Kind.choices)
    given_by = models.CharField(max_length=200, blank=True, help_text="Who signed, or who refused.")
    relation = models.CharField(max_length=60, blank=True, help_text="Relation to the patient, or 'self'.")
    witness = models.CharField(max_length=200, blank=True)
    explained_by = models.ForeignKey(
        "identity.PractitionerProfile", on_delete=models.PROTECT, related_name="+",
        help_text="The doctor who explained the operation, or who decided to go ahead in an emergency.")
    covers_anaesthesia = models.BooleanField(default=False)
    note = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=~Q(kind="given") | (filled("given_by") & filled("relation")), name="ot_consent_has_signer"),
            models.CheckConstraint(condition=Q(kind="given") | filled("note"), name="ot_no_consent_has_reason"),
        ]


class ChecklistRecord(AppendOnlyRecord):
    """One stage, confirmed. created_by is the person who confirmed it."""

    operation = models.ForeignKey(Operation, on_delete=models.PROTECT, related_name="checklists")
    stage = models.CharField(max_length=8, choices=Stage.choices)
    booking_version = models.PositiveIntegerField()
    at = models.DateTimeField()
    note = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.UniqueConstraint(fields=["operation", "stage", "booking_version"], name="ot_stage_confirmed_once")]


class ChecklistAnswer(AppendOnlyRecord):
    """`label` is the wording that was confirmed, whatever the line says later."""

    class Answer(models.TextChoices):
        YES = "yes", "Yes"
        NO = "no", "No"
        NOT_APPLICABLE = "na", "Not applicable"

    record = models.ForeignKey(ChecklistRecord, on_delete=models.PROTECT, related_name="answers")
    line = models.ForeignKey(ChecklistLine, on_delete=models.PROTECT, related_name="+")
    label = models.CharField(max_length=200)
    is_required = models.BooleanField()
    answer = models.CharField(max_length=3, choices=Answer.choices)
    note = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["line__position", "created_at"]
        constraints = [
            models.UniqueConstraint(fields=["record", "line"], name="ot_line_answered_once"),
            models.CheckConstraint(condition=Q(answer="yes") | filled("note"), name="ot_answer_not_yes_has_note"),
        ]


class TheatreEntry(AppendOnlyRecord):
    """One timed line of the anaesthesia record or of the recovery record."""

    class Record(models.TextChoices):
        ANAESTHESIA = "anaesthesia", "Anaesthesia"
        RECOVERY = "recovery", "Recovery"

    class Kind(models.TextChoices):
        ASSESSMENT = "assessment", "Assessment before anaesthesia"
        READINGS = "readings", "Readings"
        DRUG = "drug", "Medicine given"
        FLUID = "fluid", "Fluid or blood given"
        EVENT = "event", "Event or note"

    MEASURES = {"bp_systolic": (0, 300), "bp_diastolic": (0, 200), "pulse": (0, 300), "respiratory_rate": (0, 100),
                "spo2": (0, 100), "etco2": (0, 150)}

    operation = models.ForeignKey(Operation, on_delete=models.PROTECT, related_name="entries")
    record = models.CharField(max_length=11, choices=Record.choices)
    kind = models.CharField(max_length=10, choices=Kind.choices)
    at = models.DateTimeField()
    text = models.CharField(max_length=1000, blank=True)
    dose = models.CharField(max_length=60, blank=True, help_text="Dose and route, or volume.")
    # A pulse or pressure of 0 is a real reading in the theatre, unlike in ward vitals.
    bp_systolic = models.PositiveSmallIntegerField(null=True, blank=True)
    bp_diastolic = models.PositiveSmallIntegerField(null=True, blank=True)
    pulse = models.PositiveSmallIntegerField(null=True, blank=True)
    respiratory_rate = models.PositiveSmallIntegerField(null=True, blank=True)
    spo2 = models.PositiveSmallIntegerField(null=True, blank=True)
    etco2 = models.PositiveSmallIntegerField(null=True, blank=True, help_text="End-tidal CO2, mmHg.")
    corrects = models.OneToOneField("self", null=True, blank=True, on_delete=models.PROTECT, related_name="correction")

    class Meta:
        ordering = ["at", "created_at"]
        constraints = [
            models.CheckConstraint(
                condition=(~Q(kind="readings") & filled("text"))
                | (Q(kind="readings") & (Q(bp_systolic__isnull=False) | Q(pulse__isnull=False)
                                         | Q(respiratory_rate__isnull=False) | Q(spo2__isnull=False) | Q(etco2__isnull=False))),
                name="ot_entry_not_empty"),
            models.CheckConstraint(condition=~Q(kind__in=("drug", "fluid")) | filled("dose"), name="ot_given_has_dose"),
            models.CheckConstraint(
                condition=Q(bp_systolic__isnull=True, bp_diastolic__isnull=True)
                | Q(bp_systolic__isnull=False, bp_diastolic__isnull=False, bp_diastolic__lte=F("bp_systolic")),
                name="ot_entry_bp_pair"),
        ]


class Implant(AppendOnlyRecord):
    """What was left in the patient. A correction replaces a row; one with quantity 0 withdraws it."""

    operation = models.ForeignKey(Operation, on_delete=models.PROTECT, related_name="implants")
    batch = models.ForeignKey(
        "stores.StockBatch", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
        help_text="The stock it came from, when it is in the hospital's stores.")
    name = models.CharField(max_length=200)
    manufacturer = models.CharField(max_length=200, blank=True)
    batch_no = models.CharField(max_length=64, blank=True)
    serial_no = models.CharField(max_length=80, blank=True)
    expiry_date = models.DateField(null=True, blank=True)
    body_site = models.CharField(max_length=200)
    quantity = models.PositiveSmallIntegerField(default=1)
    note = models.CharField(max_length=300, blank=True)
    corrects = models.OneToOneField("self", null=True, blank=True, on_delete=models.PROTECT, related_name="correction")

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.CheckConstraint(condition=filled("name") & filled("body_site"), name="ot_implant_named"),
            models.CheckConstraint(condition=filled("batch_no") | filled("serial_no"), name="ot_implant_traceable"),
            models.CheckConstraint(
                condition=Q(quantity__gt=0) | Q(corrects__isnull=False), name="ot_implant_zero_is_a_correction"),
            models.CheckConstraint(condition=Q(serial_no="") | Q(quantity__lte=1), name="ot_implant_serial_is_one"),
            models.CheckConstraint(condition=Q(corrects__isnull=True) | filled("note"), name="ot_implant_correction_has_reason"),
        ]
        indexes = [
            models.Index(fields=["facility", "batch_no"], name="ot_implant_batch_idx"),
            models.Index(fields=["facility", "serial_no"], name="ot_implant_serial_idx"),
        ]


class OperationReturn(AppendOnlyRecord):
    """The patient leaves the theatre department. One per operation, never changed."""

    class Destination(models.TextChoices):
        WARD = "ward", "Back to the ward"
        ICU = "icu", "To intensive care"
        EMERGENCY = "emergency", "Back to Emergency"
        HOME = "home", "Home, day case"
        DIED = "died", "Died in the theatre department"

    operation = models.OneToOneField(Operation, on_delete=models.PROTECT, related_name="return_record")
    destination = models.CharField(max_length=9, choices=Destination.choices)
    at = models.DateTimeField()
    condition = models.TextField(help_text="Condition on leaving, and what the next team must know.")
    handed_to = models.CharField(max_length=200, blank=True, help_text="Who received the patient.")

    class Meta:
        constraints = [
            models.CheckConstraint(condition=filled("condition"), name="ot_return_has_condition"),
            models.CheckConstraint(condition=Q(destination="died") | filled("handed_to"), name="ot_return_has_receiver"),
        ]


# ---------------------------------------------------------------- operation note

class OperationNote(FacilityRecord):
    """The content is in OperationNoteVersion: every save adds one. After signing only addenda are added."""

    operation = models.OneToOneField(Operation, on_delete=models.PROTECT, related_name="note")
    version = models.PositiveIntegerField(default=0)
    signed_at = models.DateTimeField(null=True, blank=True)
    signed_by = models.ForeignKey(
        "identity.PractitionerProfile", null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    class Meta:
        constraints = [models.CheckConstraint(
            condition=Q(signed_at__isnull=True, signed_by__isnull=True) | Q(signed_at__isnull=False, signed_by__isnull=False),
            name="ot_note_signature_complete")]


class OperationNoteVersion(AppendOnlyRecord):
    note = models.ForeignKey(OperationNote, on_delete=models.PROTECT, related_name="versions")
    version = models.PositiveIntegerField()
    performed = models.TextField(blank=True, help_text="The operation as performed.")
    findings = models.TextField(blank=True)
    technique = models.TextField(blank=True, help_text="Steps of the operation.")
    specimens = models.TextField(blank=True)
    blood_loss = models.TextField(blank=True)
    complications = models.TextField(blank=True)
    plan = models.TextField(blank=True, help_text="Instructions after the operation.")

    class Meta:
        ordering = ["-version"]
        constraints = [models.UniqueConstraint(fields=["note", "version"], name="ot_note_version_unique")]


class OperationNoteAddendum(AppendOnlyRecord):
    note = models.ForeignKey(OperationNote, on_delete=models.PROTECT, related_name="addenda")
    text = models.TextField()

    class Meta:
        ordering = ["created_at"]
        constraints = [models.CheckConstraint(condition=filled("text"), name="ot_note_addendum_not_empty")]
