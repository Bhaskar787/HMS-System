"""OPD and EMR records.

An encounter is one visit: a folder that every note, vital sign, diagnosis,
prescription and order of that visit belongs to.

An OPD encounter is opened by the visit it comes from: an appointment at check-in, or
a walk-in ticket when the patient arrives. The source modules call apps.emr.services;
this module never reads their tables (ADR-001).

An emergency encounter has no booking behind it: apps.emergency opens it when the
patient is registered, before any doctor is assigned.
"""

from django.conf import settings

from django.db import models
from django.db.models import Q

from apps.core.models import AuditedModel


class Encounter(AuditedModel):
    class Type(models.TextChoices):
        OPD = "OP", "Outpatient (OPD)"
        ER = "ER", "Emergency"
        # Inpatient ("IP") comes with the IPD module; the constraints below already fit it.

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
        "identity.PractitionerProfile", null=True, blank=True, on_delete=models.PROTECT, related_name="encounters",
        help_text="The treating doctor. Always set for OPD; an emergency visit waits until a doctor takes it.",
    )

    # Where an OPD visit came from: an appointment or a walk-in ticket (never both).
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
                condition=(Q(encounter_type="OP", appointment__isnull=False, walk_in_ticket__isnull=True)
                           | Q(encounter_type="OP", appointment__isnull=True, walk_in_ticket__isnull=False)
                           | (~Q(encounter_type="OP") & Q(appointment__isnull=True, walk_in_ticket__isnull=True))),
                name="emr_encounter_single_source",
            ),
            models.CheckConstraint(
                condition=~Q(encounter_type="OP") | Q(practitioner__isnull=False),
                name="emr_encounter_opd_has_doctor",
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



# Plausibility limits: they catch typing mistakes (a temperature of 380, a pulse of 7).
# They are NOT clinical normal ranges, and the system never judges a value.
VITAL_LIMITS = {
    "bp_systolic": (50, 300),          # mmHg
    "bp_diastolic": (20, 200),         # mmHg
    "pulse": (20, 300),                # beats per minute
    "respiratory_rate": (4, 80),       # breaths per minute
    "temperature_c": (30, 45),         # degrees Celsius
    "spo2": (30, 100),                 # percent
    "weight_kg": (0.3, 500),
    "height_cm": (20, 272),
}
VITAL_FIELDS = list(VITAL_LIMITS)


def _limit_constraints():
    constraints = []
    for field, (low, high) in VITAL_LIMITS.items():
        constraints.append(models.CheckConstraint(
            condition=Q(**{f"{field}__isnull": True}) | Q(**{f"{field}__gte": low, f"{field}__lte": high}),
            name=f"emr_vitals_{field}_plausible",
        ))
    return constraints


class Vitals(AuditedModel):
    """One set of measurements taken at one moment, at triage or during the consultation.

    Append-only: a set is never edited or deleted. A wrong entry is
    fixed by recording a new set that points at it (`corrects`); the newest set wins.
    created_by is the nurse or doctor who recorded it."""

    encounter = models.ForeignKey(Encounter, on_delete=models.PROTECT, related_name="vitals")
    taken_at = models.DateTimeField()

    bp_systolic = models.PositiveSmallIntegerField(null=True, blank=True)
    bp_diastolic = models.PositiveSmallIntegerField(null=True, blank=True)
    pulse = models.PositiveSmallIntegerField(null=True, blank=True)
    respiratory_rate = models.PositiveSmallIntegerField(null=True, blank=True)
    temperature_c = models.DecimalField(max_digits=4, decimal_places=1, null=True, blank=True)
    spo2 = models.PositiveSmallIntegerField(null=True, blank=True)
    weight_kg = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    height_cm = models.DecimalField(max_digits=4, decimal_places=1, null=True, blank=True)
    note = models.CharField(max_length=200, blank=True)

    corrects = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="corrections",
        help_text="The earlier set this one replaces because it was entered wrongly.",
    )

    class Meta:
        verbose_name_plural = "vitals"
        ordering = ["-taken_at", "-pk"]
        constraints = [
            *_limit_constraints(),
            models.CheckConstraint(
                condition=Q(bp_systolic__isnull=True, bp_diastolic__isnull=True)
                | Q(bp_systolic__isnull=False, bp_diastolic__isnull=False),
                name="emr_vitals_bp_pair",
            ),
            models.CheckConstraint(
                condition=Q(bp_systolic__isnull=True) | Q(bp_diastolic__lt=models.F("bp_systolic")),
                name="emr_vitals_bp_diastolic_below_systolic",
            ),
            models.CheckConstraint(
                condition=Q(bp_systolic__isnull=False) | Q(pulse__isnull=False)
                | Q(respiratory_rate__isnull=False) | Q(temperature_c__isnull=False)
                | Q(spo2__isnull=False) | Q(weight_kg__isnull=False) | Q(height_cm__isnull=False),
                name="emr_vitals_at_least_one_value",
            ),
        ]
        indexes = [models.Index(fields=["encounter", "-taken_at"], name="emr_vitals_enc_taken")]

    def __str__(self):
        return f"Vitals {self.pk} for {self.encounter_id} at {self.taken_at:%Y-%m-%d %H:%M}"

    @property
    def bmi(self):
        """Body mass index, worked out (not stored): weight (kg) / height (m) squared."""
        if not self.weight_kg or not self.height_cm:
            return None
        metres = self.height_cm / 100
        return round(self.weight_kg / (metres * metres), 1)



class ClinicalNote(AuditedModel):
    """The doctor's OPD note for one visit: complaint, history, examination, assessment, plan.

    Draft first, then signed. A signed note is locked forever; anything added later is an
    addendum. `version` goes up on every save, so two people editing the
    same draft cannot silently overwrite each other."""

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        SIGNED = "signed", "Signed"

    encounter = models.OneToOneField(Encounter, on_delete=models.PROTECT, related_name="note")
    author = models.ForeignKey("identity.PractitionerProfile", on_delete=models.PROTECT, related_name="+")

    chief_complaint = models.TextField(blank=True)
    history = models.TextField(blank=True)
    examination = models.TextField(blank=True)
    assessment = models.TextField(blank=True, help_text="Clinical impression in words; coded diagnoses are separate.")
    plan = models.TextField(blank=True)

    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    version = models.PositiveIntegerField(default=1)
    signed_at = models.DateTimeField(null=True, blank=True)
    signed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(status="draft", signed_at__isnull=True)
                | Q(status="signed", signed_at__isnull=False),
                name="emr_note_signed_has_time",
            ),
        ]

    def __str__(self):
        return f"Note for {self.encounter_id} ({self.status}, v{self.version})"

    @property
    def is_signed(self):
        return self.status == self.Status.SIGNED


class NoteAddendum(AuditedModel):
    """Something added to a signed note later (a result came back, a correction).
    Append-only: never edited or deleted."""

    note = models.ForeignKey(ClinicalNote, on_delete=models.PROTECT, related_name="addenda")
    author = models.ForeignKey("identity.PractitionerProfile", on_delete=models.PROTECT, related_name="+")
    text = models.TextField()

    class Meta:
        ordering = ["created_at", "pk"]
        constraints = [
            models.CheckConstraint(condition=~Q(text=""), name="emr_addendum_not_empty"),
        ]

    def __str__(self):
        return f"Addendum {self.pk} to note {self.note_id}"




class Prescription(AuditedModel):
    """An e-prescription issued by the visit's doctor."""

    class Status(models.TextChoices):
        ISSUED = "issued", "Issued"
        CANCELLED = "cancelled", "Cancelled"

    encounter = models.ForeignKey(Encounter, on_delete=models.PROTECT, related_name="prescriptions")
    prescriber = models.ForeignKey("identity.PractitionerProfile", on_delete=models.PROTECT, related_name="+")
    prescriber_council = models.CharField(max_length=5)
    prescriber_registration_no = models.CharField(max_length=50)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ISSUED)
    issued_at = models.DateTimeField()
    advice = models.CharField(max_length=500, blank=True, help_text="General advice, e.g. 'Plenty of fluids'.")
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-issued_at", "-pk"]
        constraints = [
            models.CheckConstraint(
                condition=Q(status="issued", cancelled_at__isnull=True)
                | Q(status="cancelled", cancelled_at__isnull=False),
                name="emr_rx_cancelled_has_time",
            ),
        ]

    def __str__(self):
        return f"Prescription {self.pk} for {self.encounter_id} ({self.status})"


class PrescriptionItem(models.Model):
    """One medicine line. Drug name is free text until the pharmacy drug list exists
    (OPD/EMR plan); it will then point at the drug master."""

    class Form(models.TextChoices):
        TABLET = "tablet", "Tablet"
        CAPSULE = "capsule", "Capsule"
        SYRUP = "syrup", "Syrup / suspension"
        INJECTION = "injection", "Injection"
        DROPS = "drops", "Drops"
        OINTMENT = "ointment", "Ointment / cream"
        INHALER = "inhaler", "Inhaler"
        OTHER = "other", "Other"

    class Route(models.TextChoices):
        ORAL = "oral", "By mouth"
        IV = "iv", "Intravenous"
        IM = "im", "Intramuscular"
        SC = "sc", "Subcutaneous"
        TOPICAL = "topical", "On the skin"
        INHALED = "inhaled", "Inhaled"
        EYE = "eye", "Eye"
        EAR = "ear", "Ear"
        NASAL = "nasal", "Nose"
        RECTAL = "rectal", "Rectal"
        OTHER = "other", "Other"

    class Frequency(models.TextChoices):
        OD = "OD", "Once a day"
        BD = "BD", "Twice a day"
        TDS = "TDS", "Three times a day"
        QID = "QID", "Four times a day"
        HS = "HS", "At bedtime"
        SOS = "SOS", "When needed"
        STAT = "STAT", "Once, now"

    prescription = models.ForeignKey(Prescription, on_delete=models.PROTECT, related_name="items")
    line_no = models.PositiveSmallIntegerField()
    drug_name = models.CharField(max_length=200)
    strength = models.CharField(max_length=50, blank=True, help_text="e.g. 500 mg, 125 mg/5 ml")
    form = models.CharField(max_length=10, choices=Form.choices)
    dose = models.CharField(max_length=50, help_text="e.g. 1 tablet, 5 ml")
    route = models.CharField(max_length=10, choices=Route.choices, default=Route.ORAL)
    frequency = models.CharField(max_length=5, choices=Frequency.choices)
    duration_days = models.PositiveSmallIntegerField()
    quantity = models.PositiveIntegerField(help_text="Total to dispense, in tablets, ml, vials...")
    instructions = models.CharField(max_length=200, blank=True, help_text="e.g. after food")
    controlled = models.BooleanField(default=False, help_text="Narcotic or psychotropic (DDA controlled list).")

    class Meta:
        ordering = ["prescription_id", "line_no"]
        constraints = [
            models.UniqueConstraint(fields=["prescription", "line_no"], name="emr_rx_line_unique"),
            models.CheckConstraint(condition=Q(duration_days__gte=1, duration_days__lte=365), name="emr_rx_days_range"),
            models.CheckConstraint(condition=Q(quantity__gte=1, quantity__lte=10000), name="emr_rx_quantity_range"),
            models.CheckConstraint(condition=~Q(drug_name=""), name="emr_rx_drug_named"),
        ]

    def __str__(self):
        return f"{self.drug_name} {self.strength} {self.dose} {self.frequency} x {self.duration_days}d"

class DiagnosisCode(models.Model):
    """One entry of a diagnosis code list (ICD-10 now)."""

    class System(models.TextChoices):
        ICD10 = "ICD10", "ICD-10"
        ICD11 = "ICD11", "ICD-11"

    class Source(models.TextChoices):
        DEMO = "demo", "Demo list (development only)"
        IMPORT = "import", "Imported licensed list"

    system = models.CharField(max_length=5, choices=System.choices, default=System.ICD10)
    code = models.CharField(max_length=10)
    title = models.CharField(max_length=255)
    source = models.CharField(max_length=6, choices=Source.choices)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["system", "code"]
        constraints = [models.UniqueConstraint(fields=["system", "code"], name="emr_dxcode_unique")]
        indexes = [models.Index(fields=["system", "is_active", "code"], name="emr_dxcode_lookup")]

    def __str__(self):
        return f"{self.code} {self.title}"


class Diagnosis(AuditedModel):
    """A diagnosis recorded for one visit: a code from the list, free text, or both."""

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        REMOVED = "removed", "Removed"

    encounter = models.ForeignKey(Encounter, on_delete=models.PROTECT, related_name="diagnoses")
    author = models.ForeignKey("identity.PractitionerProfile", on_delete=models.PROTECT, related_name="+")
    code = models.ForeignKey(DiagnosisCode, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    code_system = models.CharField(max_length=5, blank=True)
    code_value = models.CharField(max_length=10, blank=True)
    code_title = models.CharField(max_length=255, blank=True)
    text = models.CharField(max_length=500, blank=True, help_text="Doctor's own words, e.g. 'viral fever'.")
    is_primary = models.BooleanField(default=False)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    removed_at = models.DateTimeField(null=True, blank=True)
    removed_reason = models.CharField(max_length=200, blank=True)

    class Meta:
        verbose_name_plural = "diagnoses"
        ordering = ["-is_primary", "created_at", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["encounter"], condition=Q(is_primary=True, status="active"),
                name="emr_dx_one_primary",
            ),
            models.UniqueConstraint(
                fields=["encounter", "code"], condition=Q(code__isnull=False, status="active"),
                name="emr_dx_code_once",
            ),
            models.CheckConstraint(condition=~Q(code_value="") | ~Q(text=""), name="emr_dx_code_or_text"),
            models.CheckConstraint(
                condition=Q(status="active", removed_at__isnull=True) | Q(status="removed", removed_at__isnull=False),
                name="emr_dx_removed_has_time",
            ),
        ]

    def __str__(self):
        label = f"{self.code_value} {self.code_title}".strip() or self.text
        return f"{label} ({'primary' if self.is_primary else 'secondary'}, {self.status})"
