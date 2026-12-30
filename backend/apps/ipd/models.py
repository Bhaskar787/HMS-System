"""Inpatient records: beds, admissions, ward care, medicines and discharge.

An Admission adds what only the ward needs to an emr.Encounter of type IP. The encounter
carries the IP number, the treating doctor and the doctor's own record (note, diagnoses,
prescriptions, vitals). This app holds two modules: `ipd` (beds, admissions, discharge)
and `nursing` (charts, medicines, shift handover).
"""
from django.db import models
from django.db.models import F, Q

from apps.emergency.models import AppendOnlyRecord, EmergencyRecord as FacilityRecord
from apps.emr.models import PrescriptionItem


def filled(name):
    return ~Q(**{name: ""})


# ---------------------------------------------------------------- setup

class BedChargeRule(AppendOnlyRecord):
    """How bed time becomes a quantity. The hospital must choose one before its first
    admission; a change adds a row and applies to later admissions only."""

    class Unit(models.TextChoices):
        DAY_CUTOFF = "day_cutoff", "Per day, a new day starts at a fixed hour"
        DAY_24H = "day_24h", "Per started 24 hours from admission"
        HOUR = "hour", "Per started hour from admission"

    class MoveRule(models.TextChoices):
        FIRST = "first", "The class held when that period started"
        LAST = "last", "The class held when that period ended"

    unit = models.CharField(max_length=10, choices=Unit.choices)
    cutoff_hour = models.PositiveSmallIntegerField(null=True, blank=True, help_text="0 to 23, hospital time.")
    move_rule = models.CharField(
        max_length=5, choices=MoveRule.choices, help_text="Which bed class is charged when the patient moves within a period.")

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.CheckConstraint(
            condition=Q(unit="day_cutoff", cutoff_hour__isnull=False, cutoff_hour__lte=23)
            | (~Q(unit="day_cutoff") & Q(cutoff_hour__isnull=True)),
            name="ipd_rule_cutoff_only_for_cutoff_days")]


class BedClass(FacilityRecord):
    """The hospital's own categories (general, cabin...). The code becomes the charge code."""

    code = models.CharField(max_length=20)
    name = models.CharField(max_length=100)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "code"], name="ipd_bed_class_code_unique"),
            models.CheckConstraint(condition=filled("code") & filled("name"), name="ipd_bed_class_named"),
        ]


class Ward(FacilityRecord):
    code = models.CharField(max_length=20)
    name = models.CharField(max_length=100)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "code"], name="ipd_ward_code_unique"),
            models.CheckConstraint(condition=filled("code") & filled("name"), name="ipd_ward_named"),
        ]


class Room(FacilityRecord):
    ward = models.ForeignKey(Ward, on_delete=models.PROTECT, related_name="rooms")
    code = models.CharField(max_length=20)
    name = models.CharField(max_length=100, blank=True)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(fields=["ward", "code"], name="ipd_room_code_unique"),
            models.CheckConstraint(condition=filled("code"), name="ipd_room_has_code"),
        ]


class Bed(FacilityRecord):
    class Status(models.TextChoices):
        AVAILABLE = "available", "Available"
        RESERVED = "reserved", "Reserved"
        OCCUPIED = "occupied", "Occupied"
        VACATED = "vacated", "Vacated, needs cleaning"
        BLOCKED = "blocked", "Blocked"

    room = models.ForeignKey(Room, on_delete=models.PROTECT, related_name="beds")
    bed_class = models.ForeignKey(BedClass, on_delete=models.PROTECT, related_name="beds")
    code = models.CharField(max_length=20)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.AVAILABLE)
    status_since = models.DateTimeField()
    blocked_reason = models.CharField(max_length=300, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(fields=["room", "code"], name="ipd_bed_code_unique"),
            models.CheckConstraint(condition=filled("code"), name="ipd_bed_has_code"),
            models.CheckConstraint(
                condition=(Q(status="blocked") & filled("blocked_reason")) | (~Q(status="blocked") & Q(blocked_reason="")),
                name="ipd_blocked_bed_has_reason"),
            models.CheckConstraint(
                condition=Q(is_active=True) | ~Q(status__in=["reserved", "occupied"]), name="ipd_bed_in_use_is_active"),
        ]


class ChecklistItem(FacilityRecord):
    """One line of the hospital's discharge checklist. None is shipped."""

    label = models.CharField(max_length=200)
    is_required = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)
    position = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["position", "created_at"]
        constraints = [models.CheckConstraint(condition=filled("label"), name="ipd_checklist_item_named")]


# ---------------------------------------------------------------- admission

class Admission(FacilityRecord):
    class Status(models.TextChoices):
        ADMITTED = "admitted", "Admitted"
        DISCHARGED = "discharged", "Left the ward"
        CANCELLED = "cancelled", "Registered by mistake"

    class Source(models.TextChoices):
        EMERGENCY = "emergency", "Emergency"
        OPD = "opd", "OPD visit"
        DIRECT = "direct", "Direct"

    encounter = models.OneToOneField("emr.Encounter", on_delete=models.PROTECT, related_name="admission")
    patient = models.ForeignKey("patients.Patient", on_delete=models.PROTECT, related_name="admissions")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ADMITTED)
    source = models.CharField(max_length=10, choices=Source.choices)
    admission_request = models.ForeignKey(
        "emergency.AdmissionRequest", null=True, blank=True, on_delete=models.PROTECT, related_name="admissions")
    opd_encounter = models.ForeignKey(
        "emr.Encounter", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    admitting_doctor = models.ForeignKey("identity.PractitionerProfile", on_delete=models.PROTECT, related_name="+")
    diagnosis = models.TextField(help_text="Provisional diagnosis or reason for admission, in the doctor's words.")
    charge_rule = models.ForeignKey(BedChargeRule, on_delete=models.PROTECT, related_name="+")
    admitted_at = models.DateTimeField()
    closed_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-admitted_at"]
        constraints = [
            models.UniqueConstraint(fields=["patient"], condition=Q(status="admitted"), name="ipd_one_open_admission"),
            models.UniqueConstraint(
                fields=["admission_request"], condition=~Q(status="cancelled") & Q(admission_request__isnull=False),
                name="ipd_request_admitted_once"),
            models.UniqueConstraint(
                fields=["opd_encounter"], condition=~Q(status="cancelled") & Q(opd_encounter__isnull=False),
                name="ipd_opd_visit_admitted_once"),
            models.CheckConstraint(
                condition=Q(source="emergency", admission_request__isnull=False, opd_encounter__isnull=True)
                | Q(source="opd", admission_request__isnull=True, opd_encounter__isnull=False)
                | Q(source="direct", admission_request__isnull=True, opd_encounter__isnull=True),
                name="ipd_admission_source_matches"),
            models.CheckConstraint(condition=filled("diagnosis"), name="ipd_admission_has_diagnosis"),
            models.CheckConstraint(
                condition=Q(status="admitted", closed_at__isnull=True) | (~Q(status="admitted") & Q(closed_at__isnull=False)),
                name="ipd_admission_closed_has_time"),
            models.CheckConstraint(
                condition=(Q(status="cancelled") & filled("cancel_reason")) | (~Q(status="cancelled") & Q(cancel_reason="")),
                name="ipd_admission_cancel_has_reason"),
        ]
        indexes = [models.Index(fields=["facility", "status", "-admitted_at"], name="ipd_admission_list_idx")]


class AdmissionParticulars(AppendOnlyRecord):
    """Attendant, consent and cost estimate. Every change adds a row; the newest one counts."""

    admission = models.ForeignKey(Admission, on_delete=models.PROTECT, related_name="particulars")
    attendant_name = models.CharField(max_length=200, blank=True)
    attendant_relation = models.CharField(max_length=60, blank=True)
    attendant_phone = models.CharField(max_length=20, blank=True)
    consent_treatment = models.BooleanField(default=False, help_text="General consent to admission and treatment is signed.")
    consent_share_information = models.BooleanField(default=False, help_text="Staff may discuss the patient with the attendant.")
    consent_estimate = models.BooleanField(default=False, help_text="The cost estimate was explained and accepted.")
    consent_by = models.CharField(max_length=200, blank=True, help_text="Who signed.")
    estimate_amount = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    estimate_note = models.CharField(max_length=500, blank=True, help_text="What the amount covers.")

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(estimate_amount__isnull=True) | Q(estimate_amount__gt=0), name="ipd_estimate_positive"),
            models.CheckConstraint(
                condition=Q(consent_estimate=False) | Q(estimate_amount__isnull=False), name="ipd_estimate_consent_has_amount"),
            models.CheckConstraint(
                condition=Q(consent_treatment=False, consent_share_information=False, consent_estimate=False)
                | filled("consent_by"), name="ipd_consent_has_signer"),
        ]


class BedStay(FacilityRecord):
    """One patient's time on one bed. The unique constraints rule out double occupancy."""

    admission = models.ForeignKey(Admission, on_delete=models.PROTECT, related_name="bed_stays")
    bed = models.ForeignKey(Bed, on_delete=models.PROTECT, related_name="stays")
    bed_class = models.ForeignKey(BedClass, on_delete=models.PROTECT, related_name="+", help_text="The bed's class at the time.")
    started_at = models.DateTimeField()
    ended_at = models.DateTimeField(null=True, blank=True)
    reason = models.CharField(max_length=300, blank=True, help_text="Why the patient moved here.")

    class Meta:
        ordering = ["started_at", "created_at"]
        constraints = [
            models.UniqueConstraint(fields=["bed"], condition=Q(ended_at__isnull=True), name="ipd_bed_one_patient"),
            models.UniqueConstraint(fields=["admission"], condition=Q(ended_at__isnull=True), name="ipd_admission_one_bed"),
            models.CheckConstraint(
                condition=Q(ended_at__isnull=True) | Q(ended_at__gte=F("started_at")), name="ipd_stay_end_after_start"),
        ]


class BedReservation(FacilityRecord):
    class Status(models.TextChoices):
        ACTIVE = "active", "Holding the bed"
        USED = "used", "Patient took the bed"
        RELEASED = "released", "Released"

    bed = models.ForeignKey(Bed, on_delete=models.PROTECT, related_name="reservations")
    patient = models.ForeignKey("patients.Patient", on_delete=models.PROTECT, related_name="bed_reservations")
    note = models.CharField(max_length=300, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    ended_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["bed"], condition=Q(status="active"), name="ipd_bed_one_reservation"),
            models.UniqueConstraint(fields=["patient"], condition=Q(status="active"), name="ipd_patient_one_reservation"),
        ]


class BedEvent(AppendOnlyRecord):
    """Every change of a bed's state."""

    bed = models.ForeignKey(Bed, on_delete=models.PROTECT, related_name="events")
    from_status = models.CharField(max_length=10, choices=Bed.Status.choices)
    to_status = models.CharField(max_length=10, choices=Bed.Status.choices)
    reason = models.CharField(max_length=300, blank=True)
    admission = models.ForeignKey(Admission, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    at = models.DateTimeField()

    class Meta:
        ordering = ["-at", "-created_at"]


class DoctorHandover(AppendOnlyRecord):
    """Who treated the patient. The first row is the admitting doctor."""

    admission = models.ForeignKey(Admission, on_delete=models.PROTECT, related_name="doctor_history")
    practitioner = models.ForeignKey("identity.PractitionerProfile", on_delete=models.PROTECT, related_name="+")
    reason = models.CharField(max_length=300, blank=True)
    at = models.DateTimeField()

    class Meta:
        ordering = ["-at", "-created_at"]


# ---------------------------------------------------------------- ward care

class WardNote(AppendOnlyRecord):
    """A doctor's round note or a nurse's note. A wrong note is fixed by one that corrects it."""

    class Kind(models.TextChoices):
        ROUND = "round", "Doctor's round"
        NURSING = "nursing", "Nursing"

    admission = models.ForeignKey(Admission, on_delete=models.PROTECT, related_name="notes")
    kind = models.CharField(max_length=8, choices=Kind.choices)
    practitioner = models.ForeignKey(
        "identity.PractitionerProfile", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    noted_at = models.DateTimeField()
    text = models.TextField()
    plan = models.TextField(blank=True)
    corrects = models.OneToOneField("self", null=True, blank=True, on_delete=models.PROTECT, related_name="correction")

    class Meta:
        ordering = ["-noted_at", "-created_at"]
        constraints = [
            models.CheckConstraint(condition=filled("text"), name="ipd_note_not_empty"),
            models.CheckConstraint(
                condition=Q(kind="round", practitioner__isnull=False) | Q(kind="nursing", practitioner__isnull=True),
                name="ipd_round_note_has_doctor"),
        ]


class FluidEntry(AppendOnlyRecord):
    """Intake or output. A correction replaces an entry; one without a volume withdraws it."""

    class Direction(models.TextChoices):
        IN = "in", "Intake"
        OUT = "out", "Output"

    class Kind(models.TextChoices):
        ORAL = "oral", "By mouth"
        IV = "iv", "IV fluid"
        FEED = "feed", "Tube feed"
        BLOOD = "blood", "Blood product"
        URINE = "urine", "Urine"
        VOMIT = "vomit", "Vomit"
        STOOL = "stool", "Stool"
        DRAIN = "drain", "Drain"
        OTHER = "other", "Other"

    admission = models.ForeignKey(Admission, on_delete=models.PROTECT, related_name="fluids")
    direction = models.CharField(max_length=3, choices=Direction.choices)
    kind = models.CharField(max_length=6, choices=Kind.choices)
    volume_ml = models.PositiveIntegerField(null=True, blank=True)
    at = models.DateTimeField()
    note = models.CharField(max_length=300, blank=True)
    corrects = models.OneToOneField("self", null=True, blank=True, on_delete=models.PROTECT, related_name="correction")

    class Meta:
        ordering = ["-at", "-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(volume_ml__gt=0) | Q(volume_ml__isnull=True, corrects__isnull=False), name="ipd_fluid_has_volume"),
            models.CheckConstraint(condition=Q(corrects__isnull=True) | filled("note"), name="ipd_fluid_correction_has_reason"),
        ]


class ShiftHandover(AppendOnlyRecord):
    """Written by the outgoing nurse. It is complete once an incoming nurse acknowledges it."""

    ward = models.ForeignKey(Ward, on_delete=models.PROTECT, related_name="handovers")
    shift = models.CharField(max_length=60, help_text="The shift that is ending, in the ward's own words.")
    summary = models.TextField()

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.CheckConstraint(condition=filled("summary") & filled("shift"), name="ipd_handover_not_empty")]


class ShiftHandoverItem(AppendOnlyRecord):
    handover = models.ForeignKey(ShiftHandover, on_delete=models.PROTECT, related_name="items")
    admission = models.ForeignKey(Admission, on_delete=models.PROTECT, related_name="+")
    note = models.TextField()

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.UniqueConstraint(fields=["handover", "admission"], name="ipd_handover_patient_once"),
            models.CheckConstraint(condition=filled("note"), name="ipd_handover_item_not_empty"),
        ]


class ShiftAcknowledgement(AppendOnlyRecord):
    handover = models.OneToOneField(ShiftHandover, on_delete=models.PROTECT, related_name="acknowledgement")
    note = models.CharField(max_length=500, blank=True)


# ---------------------------------------------------------------- medicines

class MedicationOrder(FacilityRecord):
    """A doctor's order for a medicine to be given on the ward. Never edited: it is stopped
    and ordered again. Dose times are the ordering doctor's; the system suggests none."""

    class Schedule(models.TextChoices):
        TIMES = "times", "At fixed times every day"
        AS_NEEDED = "as_needed", "When needed"
        ONCE = "once", "Once"

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        STOPPED = "stopped", "Stopped"

    admission = models.ForeignKey(Admission, on_delete=models.PROTECT, related_name="medication_orders")
    prescriber = models.ForeignKey("identity.PractitionerProfile", on_delete=models.PROTECT, related_name="+")
    prescriber_council = models.CharField(max_length=5)
    prescriber_registration_no = models.CharField(max_length=50)
    item = models.ForeignKey(
        "stores.InventoryItem", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
        help_text="The stock item, when the medicine is on the hospital's list.")
    drug_name = models.CharField(max_length=200)
    strength = models.CharField(max_length=50, blank=True)
    dose = models.CharField(max_length=50)
    route = models.CharField(max_length=10, choices=PrescriptionItem.Route.choices)
    schedule = models.CharField(max_length=10, choices=Schedule.choices)
    dose_times = models.JSONField(default=list, blank=True, help_text='Hospital times, e.g. ["08:00", "20:00"].')
    instructions = models.CharField(max_length=300, blank=True)
    is_high_alert = models.BooleanField(default=False, help_text="A second nurse must verify every dose given.")
    is_controlled = models.BooleanField(default=False)
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    stopped_at = models.DateTimeField(null=True, blank=True)
    stopped_by = models.ForeignKey(
        "identity.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    stop_reason = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.CheckConstraint(condition=filled("drug_name") & filled("dose"), name="ipd_order_drug_and_dose"),
            models.CheckConstraint(
                condition=Q(ends_at__isnull=True) | Q(ends_at__gt=F("starts_at")), name="ipd_order_ends_after_start"),
            models.CheckConstraint(
                condition=(Q(schedule="times") & ~Q(dose_times=[])) | (~Q(schedule="times") & Q(dose_times=[])),
                name="ipd_order_times_match_schedule"),
            models.CheckConstraint(
                condition=Q(status="active", stopped_at__isnull=True, stop_reason="")
                | (Q(status="stopped", stopped_at__isnull=False) & filled("stop_reason")),
                name="ipd_order_stop_has_reason"),
        ]


class DoseRecord(AppendOnlyRecord):
    """What happened to one dose. A wrong record is fixed by another that corrects it."""

    class Outcome(models.TextChoices):
        GIVEN = "given", "Given"
        HELD = "held", "Held"
        REFUSED = "refused", "Refused by the patient"
        MISSED = "missed", "Missed"
        ERROR = "error", "Entered in error"

    order = models.ForeignKey(MedicationOrder, on_delete=models.PROTECT, related_name="doses")
    scheduled_for = models.DateTimeField(null=True, blank=True)
    outcome = models.CharField(max_length=8, choices=Outcome.choices)
    acted_at = models.DateTimeField()
    dose_given = models.CharField(max_length=50, blank=True)
    reason = models.CharField(max_length=300, blank=True)
    verified_by = models.ForeignKey(
        "identity.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
        help_text="The second nurse, who signed in with their own password.")
    corrects = models.OneToOneField("self", null=True, blank=True, on_delete=models.PROTECT, related_name="correction")

    class Meta:
        ordering = ["-acted_at", "-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=(Q(outcome="given") & filled("dose_given")) | (~Q(outcome="given") & Q(dose_given="")),
                name="ipd_dose_given_has_amount"),
            models.CheckConstraint(
                condition=Q(outcome="given", corrects__isnull=True) | filled("reason"), name="ipd_dose_has_reason"),
            models.CheckConstraint(
                condition=~Q(outcome="error") | Q(corrects__isnull=False), name="ipd_dose_error_is_a_correction"),
            models.CheckConstraint(
                condition=Q(verified_by__isnull=True) | ~Q(verified_by=F("created_by")), name="ipd_dose_two_nurses"),
        ]


# ---------------------------------------------------------------- leaving

class ChecklistTick(AppendOnlyRecord):
    """The newest row for an item is its current state."""

    admission = models.ForeignKey(Admission, on_delete=models.PROTECT, related_name="checklist_ticks")
    item = models.ForeignKey(ChecklistItem, on_delete=models.PROTECT, related_name="+")
    done = models.BooleanField()
    note = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-created_at"]


class DischargeSummary(FacilityRecord):
    """The content is in SummaryVersion: every save adds one. After signing only addenda are added."""

    admission = models.OneToOneField(Admission, on_delete=models.PROTECT, related_name="summary")
    version = models.PositiveIntegerField(default=0)
    signed_at = models.DateTimeField(null=True, blank=True)
    signed_by = models.ForeignKey(
        "identity.PractitionerProfile", null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    class Meta:
        constraints = [models.CheckConstraint(
            condition=Q(signed_at__isnull=True, signed_by__isnull=True) | Q(signed_at__isnull=False, signed_by__isnull=False),
            name="ipd_summary_signature_complete")]


class SummaryVersion(AppendOnlyRecord):
    summary = models.ForeignKey(DischargeSummary, on_delete=models.PROTECT, related_name="versions")
    version = models.PositiveIntegerField()
    diagnosis = models.TextField(blank=True)
    presentation = models.TextField(blank=True, help_text="Why the patient was admitted.")
    course = models.TextField(blank=True, help_text="Course in hospital.")
    treatment = models.TextField(blank=True, help_text="Medicines given on the ward.")
    condition = models.TextField(blank=True, help_text="Condition when leaving.")
    medicines = models.TextField(blank=True, help_text="Medicines to take home.")
    advice = models.TextField(blank=True)
    follow_up = models.TextField(blank=True)

    class Meta:
        ordering = ["-version"]
        constraints = [models.UniqueConstraint(fields=["summary", "version"], name="ipd_summary_version_unique")]


class SummaryAddendum(AppendOnlyRecord):
    summary = models.ForeignKey(DischargeSummary, on_delete=models.PROTECT, related_name="addenda")
    text = models.TextField()

    class Meta:
        ordering = ["created_at"]
        constraints = [models.CheckConstraint(condition=filled("text"), name="ipd_summary_addendum_not_empty")]


class Discharge(AppendOnlyRecord):
    """How the admission ended. One per admission, never changed."""

    class Kind(models.TextChoices):
        DISCHARGE = "discharge", "Discharged"
        LAMA = "lama", "Left against medical advice"
        REFER = "refer", "Referred to another facility"
        DEATH = "death", "Died"
        ABSCONDED = "absconded", "Absconded"

    admission = models.OneToOneField(Admission, on_delete=models.PROTECT, related_name="discharge")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    at = models.DateTimeField()
    note = models.TextField(blank=True, help_text="Reason for leaving or referral, cause of death, or what is known.")
    referred_to = models.CharField(max_length=200, blank=True)
    risks_explained = models.BooleanField(default=False)
    signed_by_name = models.CharField(max_length=200, blank=True, help_text="Who signed the LAMA form.")
    signed_by_relation = models.CharField(max_length=60, blank=True)
    died_at = models.DateTimeField(null=True, blank=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(kind="discharge") | filled("note"), name="ipd_discharge_has_note"),
            models.CheckConstraint(condition=~Q(kind="refer") | filled("referred_to"), name="ipd_refer_has_destination"),
            models.CheckConstraint(
                condition=~Q(kind="lama") | (Q(risks_explained=True) & filled("signed_by_name") & filled("signed_by_relation")),
                name="ipd_lama_is_signed"),
            models.CheckConstraint(
                condition=Q(kind="death", died_at__isnull=False) | (~Q(kind="death") & Q(died_at__isnull=True)),
                name="ipd_death_has_time"),
            models.CheckConstraint(
                condition=Q(kind="absconded", last_seen_at__isnull=False)
                | (~Q(kind="absconded") & Q(last_seen_at__isnull=True)), name="ipd_absconded_has_last_seen"),
        ]


class SettlementClearance(AppendOnlyRecord):
    """The exception: a named person let the patient leave before the bill was settled."""

    admission = models.OneToOneField(Admission, on_delete=models.PROTECT, related_name="clearance")
    reason = models.CharField(max_length=300)

    class Meta:
        constraints = [models.CheckConstraint(condition=filled("reason"), name="ipd_clearance_has_reason")]


class GatePass(AppendOnlyRecord):
    admission = models.OneToOneField(Admission, on_delete=models.PROTECT, related_name="gate_pass")
    number = models.CharField(max_length=20, editable=False, help_text="e.g. GP-2083-0000012")
    released_to = models.CharField(max_length=200, help_text="Who left with the patient, or 'self'.")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["facility", "number"], name="ipd_gate_pass_number_unique"),
            models.CheckConstraint(condition=filled("released_to"), name="ipd_gate_pass_released_to"),
        ]
