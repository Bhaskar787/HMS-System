"""Support services (P3): CSSD, Dietary, Housekeeping & Laundry, Ambulance, Biomedical, MRD, Feedback."""
import uuid

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from apps.core.errors import AppendOnlyError
from apps.core.models import AuditedModel
from apps.core.tenant_context import TenantScopedManagerMixin
from apps.stores.models import TenantOwnedMixin


def filled(name):
    return ~Q(**{name: ""})


class SupportRecord(TenantOwnedMixin, AuditedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    class Meta:
        abstract = True


class AppendOnlySupportQuerySet(models.QuerySet):
    def _refuse(self, *args, **kwargs):
        raise AppendOnlyError("Statutory register entries are append-only.")

    update = delete = bulk_create = bulk_update = _refuse


class AppendOnlySupportManager(
    TenantScopedManagerMixin, models.Manager.from_queryset(AppendOnlySupportQuerySet)
):
    pass


class AppendOnlySupportRecord(SupportRecord):
    objects = AppendOnlySupportManager()
    unscoped = AppendOnlySupportQuerySet.as_manager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise AppendOnlyError("Statutory register entries are append-only.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("Statutory register entries cannot be deleted.")


# ---------------------------------------------------------------- CSSD

class SteriliserMachine(SupportRecord):
    class MachineType(models.TextChoices):
        AUTOCLAVE = "autoclave", "Steam autoclave"
        ETO = "eto", "Ethylene oxide (EtO)"
        PLASMA = "plasma", "Hydrogen peroxide plasma"
        DRY_HEAT = "dry_heat", "Dry heat"

    code = models.CharField(max_length=32)
    name = models.CharField(max_length=160)
    machine_type = models.CharField(max_length=16, choices=MachineType.choices, default=MachineType.AUTOCLAVE)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "code"], name="cssd_machine_code_unique"),
            models.CheckConstraint(condition=filled("code") & filled("name"), name="cssd_machine_named"),
        ]


class SterilisationCycle(SupportRecord):
    class IndicatorResult(models.TextChoices):
        PENDING = "pending", "Pending"
        PASS = "pass", "Pass"
        FAIL = "fail", "Fail"

    class Status(models.TextChoices):
        RUNNING = "running", "Running"
        PASSED = "passed", "Passed"
        FAILED = "failed", "Failed"

    load_number = models.CharField(max_length=40, editable=False)
    machine = models.ForeignKey(SteriliserMachine, on_delete=models.PROTECT, related_name="cycles")
    started_at = models.DateTimeField()
    completed_at = models.DateTimeField(null=True, blank=True)
    temperature_c = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    pressure_kpa = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    bi_result = models.CharField(max_length=10, choices=IndicatorResult.choices, default=IndicatorResult.PENDING)
    ci_result = models.CharField(max_length=10, choices=IndicatorResult.choices, default=IndicatorResult.PENDING)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.RUNNING)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-started_at", "-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "load_number"], name="cssd_cycle_load_unique"),
            models.CheckConstraint(
                condition=~Q(status="passed") | (Q(bi_result="pass") & Q(ci_result="pass")),
                name="cssd_passed_cycle_indicators_pass",
            ),
        ]


class InstrumentTray(SupportRecord):
    class Status(models.TextChoices):
        DIRTY = "dirty", "Dirty / needs sterilisation"
        STERILISING = "sterilising", "In sterilisation cycle"
        STERILE = "sterile", "Sterile / ready to issue"
        ISSUED = "issued", "Issued"
        RETIRED = "retired", "Retired"

    code = models.CharField(max_length=32)
    name = models.CharField(max_length=160)
    department = models.ForeignKey("core.Department", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    item_summary = models.TextField(blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.DIRTY)
    current_cycle = models.ForeignKey(SterilisationCycle, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "code"], name="cssd_tray_code_unique"),
            models.CheckConstraint(condition=filled("code") & filled("name"), name="cssd_tray_named"),
        ]


class SterilisationCycleTray(SupportRecord):
    cycle = models.ForeignKey(SterilisationCycle, on_delete=models.PROTECT, related_name="cycle_trays")
    tray = models.ForeignKey(InstrumentTray, on_delete=models.PROTECT, related_name="cycle_entries")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["cycle", "tray"], name="cssd_cycle_tray_once"),
        ]


class TrayIssue(SupportRecord):
    class Status(models.TextChoices):
        ISSUED = "issued", "Issued"
        RETURNED = "returned", "Returned"
        DECONTAMINATED = "decontaminated", "Decontaminated"

    issue_number = models.CharField(max_length=40, editable=False)
    tray = models.ForeignKey(InstrumentTray, on_delete=models.PROTECT, related_name="issues")
    cycle = models.ForeignKey(SterilisationCycle, on_delete=models.PROTECT, related_name="issues")
    operation = models.ForeignKey(
        "ot.Operation", null=True, blank=True, on_delete=models.PROTECT, related_name="cssd_tray_issues"
    )
    admission = models.ForeignKey(
        "ipd.Admission", null=True, blank=True, on_delete=models.PROTECT, related_name="cssd_tray_issues"
    )
    patient = models.ForeignKey(
        "patients.Patient", null=True, blank=True, on_delete=models.PROTECT, related_name="cssd_tray_issues"
    )
    destination_label = models.CharField(max_length=160)
    issued_to_name = models.CharField(max_length=120, blank=True)
    issued_at = models.DateTimeField()
    returned_at = models.DateTimeField(null=True, blank=True)
    decontaminated_at = models.DateTimeField(null=True, blank=True)
    decontamination_notes = models.CharField(max_length=300, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ISSUED)

    class Meta:
        ordering = ["-issued_at", "-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "issue_number"], name="cssd_issue_number_unique"),
            models.UniqueConstraint(
                fields=["tray"], condition=Q(status="issued"), name="cssd_one_active_issue_per_tray"
            ),
            models.CheckConstraint(condition=filled("destination_label"), name="cssd_issue_has_destination"),
        ]
        indexes = [
            models.Index(fields=["facility", "status", "-issued_at"], name="cssd_issue_status_idx"),
            models.Index(fields=["patient", "-issued_at"], name="cssd_issue_patient_idx"),
        ]


# ---------------------------------------------------------------- Dietary

class DietType(SupportRecord):
    code = models.CharField(max_length=32)
    name = models.CharField(max_length=120)
    description = models.CharField(max_length=300, blank=True)
    is_npo = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "code"], name="dietary_type_code_unique"),
            models.CheckConstraint(condition=filled("code") & filled("name"), name="dietary_type_named"),
        ]


class DietOrder(SupportRecord):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        SUPERSEDED = "superseded", "Superseded"
        STOPPED = "stopped", "Stopped"

    admission = models.ForeignKey("ipd.Admission", on_delete=models.PROTECT, related_name="diet_orders")
    patient = models.ForeignKey("patients.Patient", on_delete=models.PROTECT, related_name="diet_orders")
    diet_type = models.ForeignKey(DietType, on_delete=models.PROTECT, related_name="orders")
    allergies_note = models.CharField(max_length=300, blank=True)
    meal_notes = models.CharField(max_length=300, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.ACTIVE)
    ordered_at = models.DateTimeField()
    stopped_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-ordered_at", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["admission"], condition=Q(status="active"), name="dietary_one_active_order_per_admission"
            ),
        ]
        indexes = [
            models.Index(fields=["facility", "status", "-ordered_at"], name="dietary_order_status_idx"),
        ]


class MealDelivery(SupportRecord):
    class MealSlot(models.TextChoices):
        BREAKFAST = "breakfast", "Breakfast"
        LUNCH = "lunch", "Lunch"
        DINNER = "dinner", "Dinner"
        SNACK = "snack", "Snack"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        DELIVERED = "delivered", "Delivered"
        SKIPPED = "skipped", "Skipped"

    diet_order = models.ForeignKey(DietOrder, on_delete=models.PROTECT, related_name="deliveries")
    meal_date = models.DateField()
    meal_slot = models.CharField(max_length=12, choices=MealSlot.choices)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    delivered_at = models.DateTimeField(null=True, blank=True)
    delivered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    notes = models.CharField(max_length=250, blank=True)

    class Meta:
        ordering = ["-meal_date", "meal_slot"]
        constraints = [
            models.UniqueConstraint(
                fields=["diet_order", "meal_date", "meal_slot"], name="dietary_one_slot_per_day"
            ),
        ]


# ---------------------------------------------------------------- Housekeeping & Laundry

class CleaningTask(SupportRecord):
    class Priority(models.TextChoices):
        ROUTINE = "routine", "Routine"
        URGENT = "urgent", "Urgent"
        STAT = "stat", "STAT"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        IN_PROGRESS = "in_progress", "In progress"
        COMPLETED = "completed", "Completed"
        VERIFIED = "verified", "Verified"

    class Source(models.TextChoices):
        MANUAL = "manual", "Manual request"
        BED_VACATED = "bed_vacated", "Auto-triggered on bed vacated"

    OPEN = ("pending", "in_progress")

    task_number = models.CharField(max_length=40, editable=False)
    bed = models.ForeignKey("ipd.Bed", null=True, blank=True, on_delete=models.PROTECT, related_name="cleaning_tasks")
    ward = models.ForeignKey("ipd.Ward", null=True, blank=True, on_delete=models.PROTECT, related_name="cleaning_tasks")
    area_name = models.CharField(max_length=160)
    priority = models.CharField(max_length=10, choices=Priority.choices, default=Priority.ROUTINE)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    source = models.CharField(max_length=16, choices=Source.choices, default=Source.MANUAL)
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    notes = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "task_number"], name="housekeeping_task_number_unique"),
            models.UniqueConstraint(
                fields=["bed"],
                condition=Q(bed__isnull=False, status__in=["pending", "in_progress"]),
                name="housekeeping_one_open_task_per_bed",
            ),
            models.CheckConstraint(condition=filled("area_name"), name="housekeeping_task_has_area"),
        ]
        indexes = [
            models.Index(fields=["facility", "status", "-created_at"], name="housekeeping_task_status_idx"),
        ]


class LaundryBatch(SupportRecord):
    class Status(models.TextChoices):
        SENT = "sent", "Sent to laundry"
        WASHED = "washed", "Washed"
        RETURNED = "returned", "Returned to ward"

    batch_number = models.CharField(max_length=40, editable=False)
    ward = models.ForeignKey("ipd.Ward", null=True, blank=True, on_delete=models.PROTECT, related_name="laundry_batches")
    department = models.ForeignKey("core.Department", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    item_description = models.CharField(max_length=250)
    sent_count = models.PositiveIntegerField()
    returned_count = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.SENT)
    sent_at = models.DateTimeField()
    washed_at = models.DateTimeField(null=True, blank=True)
    returned_at = models.DateTimeField(null=True, blank=True)
    notes = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-sent_at", "-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "batch_number"], name="housekeeping_laundry_batch_unique"),
            models.CheckConstraint(condition=Q(sent_count__gt=0), name="housekeeping_laundry_sent_positive"),
            models.CheckConstraint(condition=Q(returned_count__lte=F("sent_count")), name="housekeeping_laundry_ret_valid"),
        ]


# ---------------------------------------------------------------- Ambulance & Transport

class AmbulanceVehicle(SupportRecord):
    class VehicleType(models.TextChoices):
        BLS = "bls", "Basic Life Support (BLS)"
        ALS = "als", "Advanced Life Support (ALS)"

    code = models.CharField(max_length=32)
    plate_number = models.CharField(max_length=32)
    vehicle_type = models.CharField(max_length=8, choices=VehicleType.choices, default=VehicleType.BLS)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "code"], name="ambulance_vehicle_code_unique"),
            models.UniqueConstraint(fields=["facility", "plate_number"], name="ambulance_vehicle_plate_unique"),
            models.CheckConstraint(
                condition=filled("code") & filled("plate_number"), name="ambulance_vehicle_named"
            ),
        ]


class AmbulanceTrip(SupportRecord):
    class Status(models.TextChoices):
        DISPATCHED = "dispatched", "Dispatched"
        EN_ROUTE = "en_route", "En route"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    ACTIVE = ("dispatched", "en_route")

    trip_number = models.CharField(max_length=40, editable=False)
    vehicle = models.ForeignKey(AmbulanceVehicle, on_delete=models.PROTECT, related_name="trips")
    patient = models.ForeignKey(
        "patients.Patient", null=True, blank=True, on_delete=models.PROTECT, related_name="ambulance_trips"
    )
    pickup_location = models.CharField(max_length=200)
    drop_location = models.CharField(max_length=200)
    crew_notes = models.CharField(max_length=300, blank=True)
    start_odometer = models.PositiveIntegerField()
    end_odometer = models.PositiveIntegerField(null=True, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DISPATCHED)
    dispatched_at = models.DateTimeField()
    en_route_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=250, blank=True)

    class Meta:
        ordering = ["-dispatched_at", "-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "trip_number"], name="ambulance_trip_number_unique"),
            models.UniqueConstraint(
                fields=["vehicle"],
                condition=Q(status__in=["dispatched", "en_route"]),
                name="ambulance_one_active_trip_per_vehicle",
            ),
            models.CheckConstraint(
                condition=filled("pickup_location") & filled("drop_location"), name="ambulance_trip_locations"
            ),
            models.CheckConstraint(
                condition=Q(end_odometer__isnull=True) | Q(end_odometer__gte=F("start_odometer")),
                name="ambulance_trip_odometer_valid",
            ),
        ]
        indexes = [
            models.Index(fields=["facility", "status", "-dispatched_at"], name="ambulance_trip_status_idx"),
        ]


# ---------------------------------------------------------------- Biomedical Assets

class EquipmentAsset(SupportRecord):
    class Status(models.TextChoices):
        OPERATIONAL = "operational", "Operational"
        MAINTENANCE = "maintenance", "Under maintenance"
        DOWN = "down", "Down / out of service"
        RETIRED = "retired", "Retired"

    asset_tag = models.CharField(max_length=40)
    serial_number = models.CharField(max_length=80, blank=True)
    name = models.CharField(max_length=200)
    manufacturer = models.CharField(max_length=160, blank=True)
    model_name = models.CharField(max_length=160, blank=True)
    vendor_name = models.CharField(max_length=160, blank=True)
    department = models.ForeignKey("core.Department", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    ward = models.ForeignKey("ipd.Ward", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    warranty_expiry = models.DateField(null=True, blank=True)
    calibration_due_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.OPERATIONAL)

    class Meta:
        ordering = ["asset_tag"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "asset_tag"], name="biomedical_asset_tag_unique"),
            models.CheckConstraint(condition=filled("asset_tag") & filled("name"), name="biomedical_asset_named"),
        ]


class MaintenanceSchedule(SupportRecord):
    asset = models.ForeignKey(EquipmentAsset, on_delete=models.PROTECT, related_name="maintenance_schedules")
    title = models.CharField(max_length=160)
    interval_days = models.PositiveIntegerField()
    last_performed_on = models.DateField(null=True, blank=True)
    next_due_on = models.DateField()
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["next_due_on", "title"]
        constraints = [
            models.CheckConstraint(condition=Q(interval_days__gt=0) & filled("title"), name="biomedical_pm_valid"),
        ]


class BreakdownTicket(SupportRecord):
    class Priority(models.TextChoices):
        LOW = "low", "Low"
        MEDIUM = "medium", "Medium"
        HIGH = "high", "High"
        CRITICAL = "critical", "Critical"

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        ASSIGNED = "assigned", "Assigned"
        RESOLVED = "resolved", "Resolved"

    OPEN = ("open", "assigned")

    ticket_number = models.CharField(max_length=40, editable=False)
    asset = models.ForeignKey(EquipmentAsset, on_delete=models.PROTECT, related_name="breakdown_tickets")
    reported_issue = models.TextField()
    priority = models.CharField(max_length=10, choices=Priority.choices, default=Priority.MEDIUM)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    assigned_at = models.DateTimeField(null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolution_notes = models.TextField(blank=True)
    parts_cost_note = models.CharField(max_length=250, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "ticket_number"], name="biomedical_ticket_number_unique"),
            models.CheckConstraint(condition=filled("reported_issue"), name="biomedical_ticket_has_issue"),
        ]


# ---------------------------------------------------------------- MRD (Medical Records & Statutory Registers)

class RecordFolder(SupportRecord):
    class Status(models.TextChoices):
        IN_MRD = "in_mrd", "In MRD"
        BORROWED = "borrowed", "Borrowed"

    folder_number = models.CharField(max_length=40, editable=False)
    patient = models.ForeignKey("patients.Patient", on_delete=models.PROTECT, related_name="mrd_folders")
    current_location = models.CharField(max_length=160)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.IN_MRD)
    borrowed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    borrowed_by_name = models.CharField(max_length=120, blank=True)
    borrowed_at = models.DateTimeField(null=True, blank=True)
    due_back_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["folder_number"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "folder_number"], name="mrd_folder_number_unique"),
            models.UniqueConstraint(fields=["facility", "patient"], name="mrd_one_folder_per_patient_facility"),
            models.CheckConstraint(condition=filled("current_location"), name="mrd_folder_has_location"),
        ]


class CodingReview(SupportRecord):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending review"
        SIGNED_OFF = "signed_off", "Signed off"

    encounter = models.ForeignKey("emr.Encounter", on_delete=models.PROTECT, related_name="coding_reviews")
    patient = models.ForeignKey("patients.Patient", on_delete=models.PROTECT, related_name="coding_reviews")
    icd_codes = models.JSONField(default=list)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    notes = models.TextField(blank=True)
    signed_off_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    signed_off_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "encounter"], name="mrd_one_review_per_encounter"),
        ]


class BirthRegister(AppendOnlySupportRecord):
    register_number = models.CharField(max_length=40, editable=False)
    mother = models.ForeignKey(
        "patients.Patient", null=True, blank=True, on_delete=models.PROTECT, related_name="birth_register_entries"
    )
    admission = models.ForeignKey(
        "ipd.Admission", null=True, blank=True, on_delete=models.PROTECT, related_name="birth_register_entries"
    )
    newborn_name = models.CharField(max_length=160, blank=True)
    sex = models.CharField(max_length=16)
    birth_datetime = models.DateTimeField()
    weight_grams = models.PositiveIntegerField(null=True, blank=True)
    delivery_type = models.CharField(max_length=60, blank=True)
    attendant_name = models.CharField(max_length=120, blank=True)
    notes = models.TextField(blank=True)
    corrects = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="corrections"
    )
    correction_reason = models.CharField(max_length=250, blank=True)

    class Meta:
        ordering = ["-birth_datetime", "-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "register_number"], name="mrd_birth_register_no_unique"),
            models.UniqueConstraint(
                fields=["corrects"], condition=Q(corrects__isnull=False), name="mrd_birth_one_correction"
            ),
            models.CheckConstraint(condition=filled("sex"), name="mrd_birth_has_sex"),
        ]


class DeathRegister(AppendOnlySupportRecord):
    register_number = models.CharField(max_length=40, editable=False)
    patient = models.ForeignKey(
        "patients.Patient", null=True, blank=True, on_delete=models.PROTECT, related_name="death_register_entries"
    )
    admission = models.ForeignKey(
        "ipd.Admission", null=True, blank=True, on_delete=models.PROTECT, related_name="death_register_entries"
    )
    deceased_name = models.CharField(max_length=160)
    sex = models.CharField(max_length=16, blank=True)
    death_datetime = models.DateTimeField()
    cause_of_death = models.CharField(max_length=300)
    certifying_doctor_name = models.CharField(max_length=120, blank=True)
    notes = models.TextField(blank=True)
    corrects = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="corrections"
    )
    correction_reason = models.CharField(max_length=250, blank=True)

    class Meta:
        ordering = ["-death_datetime", "-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "register_number"], name="mrd_death_register_no_unique"),
            models.UniqueConstraint(
                fields=["corrects"], condition=Q(corrects__isnull=False), name="mrd_death_one_correction"
            ),
            models.CheckConstraint(
                condition=filled("deceased_name") & filled("cause_of_death"), name="mrd_death_named"
            ),
        ]


# ---------------------------------------------------------------- Feedback & Grievances

class FeedbackConfig(SupportRecord):
    praise_sla_hours = models.PositiveIntegerField(null=True, blank=True)
    complaint_sla_hours = models.PositiveIntegerField(null=True, blank=True)
    grievance_sla_hours = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["facility"], name="feedback_one_config_per_facility"),
        ]


class FeedbackEntry(SupportRecord):
    class EntryType(models.TextChoices):
        PRAISE = "praise", "Praise"
        COMPLAINT = "complaint", "Complaint"
        GRIEVANCE = "grievance", "Grievance"

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        IN_REVIEW = "in_review", "In review"
        ESCALATED = "escalated", "Escalated"
        RESOLVED = "resolved", "Resolved"

    OPEN = ("open", "in_review", "escalated")

    entry_number = models.CharField(max_length=40, editable=False)
    entry_type = models.CharField(max_length=12, choices=EntryType.choices)
    category = models.CharField(max_length=80)
    patient = models.ForeignKey(
        "patients.Patient", null=True, blank=True, on_delete=models.PROTECT, related_name="feedback_entries"
    )
    submitter_name = models.CharField(max_length=120, blank=True)
    summary = models.CharField(max_length=200)
    details = models.TextField(blank=True)
    sla_target_hours = models.PositiveIntegerField(null=True, blank=True)
    sla_due_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.OPEN)
    response_note = models.TextField(blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "entry_number"], name="feedback_entry_number_unique"),
            models.CheckConstraint(
                condition=filled("category") & filled("summary"), name="feedback_entry_has_summary"
            ),
        ]
        indexes = [
            models.Index(fields=["facility", "status", "-created_at"], name="feedback_entry_status_idx"),
        ]
