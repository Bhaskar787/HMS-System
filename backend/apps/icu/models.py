"""Intensive care charting. An ICU patient is an ordinary admission whose bed is in a ward the
hospital has marked as ICU or HDU; there is no second admission. Vitals live in the EMR and
fluids in the ward's intake and output, so every screen shows the same figures.
"""
from django.db import models
from django.db.models import F, Q

from apps.emergency.models import AppendOnlyRecord, EmergencyRecord as FacilityRecord
from apps.ipd.models import filled


class IcuUnit(FacilityRecord):
    """A ward that is intensive care from `started_at` until `ended_at`."""

    class Kind(models.TextChoices):
        ICU = "icu", "ICU"
        HDU = "hdu", "HDU"

    ward = models.ForeignKey("ipd.Ward", on_delete=models.PROTECT, related_name="icu_units")
    kind = models.CharField(max_length=3, choices=Kind.choices)
    started_at = models.DateTimeField()
    ended_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["ward__name", "started_at"]
        constraints = [
            models.UniqueConstraint(fields=["ward"], condition=Q(ended_at__isnull=True), name="icu_ward_one_unit"),
            models.CheckConstraint(
                condition=Q(ended_at__isnull=True) | Q(ended_at__gte=F("started_at")), name="icu_unit_end_after_start"),
        ]


# Limits only catch typing mistakes. They say nothing about what is right for a patient.
VENTILATOR_LIMITS = {
    "fio2": (21, 100), "peep": (0, 50), "tidal_volume": (1, 3000), "set_rate": (0, 150), "pressure_support": (0, 80),
    "peak_pressure": (0, 120),
}
GCS_LIMITS = {"gcs_eye": (1, 4), "gcs_verbal": (1, 5), "gcs_motor": (1, 6)}


def _in_range(limits):
    return [models.CheckConstraint(
        condition=Q(**{f"{name}__isnull": True}) | Q(**{f"{name}__gte": low, f"{name}__lte": high}), name=f"icu_{name}_range")
        for name, (low, high) in limits.items()]


class FlowsheetEntry(AppendOnlyRecord):
    """One set of observations at one moment. A wrong entry is fixed by one that corrects it."""

    admission = models.ForeignKey("ipd.Admission", on_delete=models.PROTECT, related_name="icu_entries")
    at = models.DateTimeField()
    vitals = models.ForeignKey(
        "emr.Vitals", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
        help_text="The vitals recorded with this entry. The figures are kept in the EMR only.")
    ventilator_mode = models.CharField(max_length=60, blank=True, help_text="The mode in the unit's own words. Empty: not ventilated or not recorded.")
    fio2 = models.PositiveSmallIntegerField(null=True, blank=True, help_text="Percent.")
    peep = models.PositiveSmallIntegerField(null=True, blank=True, help_text="cmH2O.")
    tidal_volume = models.PositiveSmallIntegerField(null=True, blank=True, help_text="ml.")
    set_rate = models.PositiveSmallIntegerField(null=True, blank=True, help_text="Breaths per minute set on the machine.")
    pressure_support = models.PositiveSmallIntegerField(null=True, blank=True, help_text="cmH2O.")
    peak_pressure = models.PositiveSmallIntegerField(null=True, blank=True, help_text="cmH2O.")
    gcs_eye = models.PositiveSmallIntegerField(null=True, blank=True)
    gcs_verbal = models.PositiveSmallIntegerField(null=True, blank=True)
    gcs_motor = models.PositiveSmallIntegerField(null=True, blank=True)
    verbal_not_testable = models.BooleanField(default=False, help_text="For example, the patient has a breathing tube.")
    note = models.CharField(max_length=500, blank=True)
    corrects = models.OneToOneField("self", null=True, blank=True, on_delete=models.PROTECT, related_name="correction")

    class Meta:
        ordering = ["at", "created_at"]
        constraints = [
            *_in_range(VENTILATOR_LIMITS), *_in_range(GCS_LIMITS),
            models.CheckConstraint(
                condition=Q(vitals__isnull=False) | filled("ventilator_mode") | filled("note") | Q(gcs_eye__isnull=False),
                name="icu_entry_not_empty"),
            models.CheckConstraint(
                condition=filled("ventilator_mode") | Q(**{f"{name}__isnull": True for name in VENTILATOR_LIMITS}),
                name="icu_ventilator_has_mode"),
            models.CheckConstraint(
                condition=Q(gcs_eye__isnull=True, gcs_verbal__isnull=True, gcs_motor__isnull=True, verbal_not_testable=False)
                | Q(gcs_eye__isnull=False, gcs_verbal__isnull=False, gcs_motor__isnull=False, verbal_not_testable=False)
                | Q(gcs_eye__isnull=False, gcs_verbal__isnull=True, gcs_motor__isnull=False, verbal_not_testable=True),
                name="icu_gcs_complete"),
            models.CheckConstraint(condition=Q(corrects__isnull=True) | filled("note"), name="icu_correction_has_reason"),
        ]
        indexes = [models.Index(fields=["admission", "at"], name="icu_entry_time_idx")]

    @property
    def gcs_total(self):
        """The sum of the three components, or None when speech could not be tested."""
        parts = (self.gcs_eye, self.gcs_verbal, self.gcs_motor)
        return None if None in parts else sum(parts)


SOFA_PARTS = ("respiration", "coagulation", "liver", "cardiovascular", "nervous_system", "kidney")


class SofaScore(AppendOnlyRecord):
    """Six scores chosen by staff. The system adds them up; it never works them out or advises."""

    admission = models.ForeignKey("ipd.Admission", on_delete=models.PROTECT, related_name="sofa_scores")
    at = models.DateTimeField()
    respiration = models.PositiveSmallIntegerField(null=True, blank=True)
    coagulation = models.PositiveSmallIntegerField(null=True, blank=True)
    liver = models.PositiveSmallIntegerField(null=True, blank=True)
    cardiovascular = models.PositiveSmallIntegerField(null=True, blank=True)
    nervous_system = models.PositiveSmallIntegerField(null=True, blank=True)
    kidney = models.PositiveSmallIntegerField(null=True, blank=True)
    note = models.CharField(max_length=500, blank=True)
    corrects = models.OneToOneField("self", null=True, blank=True, on_delete=models.PROTECT, related_name="correction")

    class Meta:
        ordering = ["-at", "-created_at"]
        constraints = [
            *_in_range({name: (0, 4) for name in SOFA_PARTS}),
            models.CheckConstraint(
                condition=~Q(**{f"{name}__isnull": True for name in SOFA_PARTS}), name="icu_sofa_not_empty"),
            models.CheckConstraint(condition=Q(corrects__isnull=True) | filled("note"), name="icu_sofa_correction_has_reason"),
        ]

    @property
    def total(self):
        """None until all six are scored: a partial sum would look like a low score."""
        parts = [getattr(self, name) for name in SOFA_PARTS]
        return None if None in parts else sum(parts)
