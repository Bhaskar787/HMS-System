"""DRF serializers for all 7 support modules."""
from django.utils import timezone
from rest_framework import serializers

from .models import (
    AmbulanceTrip,
    AmbulanceVehicle,
    BirthRegister,
    BreakdownTicket,
    CleaningTask,
    CodingReview,
    DeathRegister,
    DietOrder,
    DietType,
    EquipmentAsset,
    FeedbackConfig,
    FeedbackEntry,
    InstrumentTray,
    LaundryBatch,
    MaintenanceSchedule,
    MealDelivery,
    RecordFolder,
    SterilisationCycle,
    SteriliserMachine,
    TrayIssue,
)


# ---------------------------------------------------------------- CSSD

class SteriliserMachineSerializer(serializers.ModelSerializer):
    class Meta:
        model = SteriliserMachine
        fields = ("id", "code", "name", "machine_type", "is_active")


class SteriliserMachineInputSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=32)
    name = serializers.CharField(max_length=160)
    machine_type = serializers.ChoiceField(choices=SteriliserMachine.MachineType.choices, default=SteriliserMachine.MachineType.AUTOCLAVE)


class InstrumentTraySerializer(serializers.ModelSerializer):
    department_name = serializers.CharField(source="department.name", default="", read_only=True)
    current_cycle_load = serializers.CharField(source="current_cycle.load_number", default="", read_only=True)

    class Meta:
        model = InstrumentTray
        fields = ("id", "code", "name", "department_id", "department_name", "item_summary", "status", "current_cycle_id", "current_cycle_load", "is_active")


class InstrumentTrayInputSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=32)
    name = serializers.CharField(max_length=160)
    department_id = serializers.IntegerField(required=False, allow_null=True)
    item_summary = serializers.CharField(required=False, allow_blank=True, default="")


class CycleTrayRowSerializer(serializers.Serializer):
    tray_id = serializers.UUIDField(source="tray.id")
    tray_code = serializers.CharField(source="tray.code")
    tray_name = serializers.CharField(source="tray.name")


class SterilisationCycleSerializer(serializers.ModelSerializer):
    machine_code = serializers.CharField(source="machine.code", read_only=True)
    machine_name = serializers.CharField(source="machine.name", read_only=True)
    trays = CycleTrayRowSerializer(source="cycle_trays", many=True, read_only=True)

    class Meta:
        model = SterilisationCycle
        fields = (
            "id", "load_number", "machine_id", "machine_code", "machine_name",
            "started_at", "completed_at", "temperature_c", "pressure_kpa",
            "bi_result", "ci_result", "status", "notes", "trays",
        )


class StartCycleInputSerializer(serializers.Serializer):
    machine_id = serializers.UUIDField()
    tray_ids = serializers.ListField(child=serializers.UUIDField(), allow_empty=False)
    temperature_c = serializers.DecimalField(max_digits=6, decimal_places=2, required=False, allow_null=True)
    pressure_kpa = serializers.DecimalField(max_digits=7, decimal_places=2, required=False, allow_null=True)
    notes = serializers.CharField(required=False, allow_blank=True, default="")


class CompleteCycleInputSerializer(serializers.Serializer):
    bi_result = serializers.ChoiceField(choices=[("pass", "Pass"), ("fail", "Fail")])
    ci_result = serializers.ChoiceField(choices=[("pass", "Pass"), ("fail", "Fail")])
    temperature_c = serializers.DecimalField(max_digits=6, decimal_places=2, required=False, allow_null=True)
    pressure_kpa = serializers.DecimalField(max_digits=7, decimal_places=2, required=False, allow_null=True)
    notes = serializers.CharField(required=False, allow_blank=True, default="")


class TrayIssueSerializer(serializers.ModelSerializer):
    tray_code = serializers.CharField(source="tray.code", read_only=True)
    tray_name = serializers.CharField(source="tray.name", read_only=True)
    load_number = serializers.CharField(source="cycle.load_number", read_only=True)
    patient_uhid = serializers.CharField(source="patient.uhid", default="", read_only=True)
    patient_name = serializers.CharField(source="patient.name", default="", read_only=True)
    operation_number = serializers.CharField(source="operation.number", default="", read_only=True)

    class Meta:
        model = TrayIssue
        fields = (
            "id", "issue_number", "tray_id", "tray_code", "tray_name", "cycle_id", "load_number",
            "operation_id", "operation_number", "admission_id", "patient_id", "patient_uhid", "patient_name",
            "destination_label", "issued_to_name", "issued_at", "returned_at", "decontaminated_at",
            "decontamination_notes", "status",
        )


class IssueTrayInputSerializer(serializers.Serializer):
    tray_id = serializers.UUIDField()
    operation_id = serializers.UUIDField(required=False, allow_null=True)
    admission_id = serializers.UUIDField(required=False, allow_null=True)
    destination_label = serializers.CharField(max_length=160, required=False, allow_blank=True, default="")
    issued_to_name = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")


class ReturnTrayInputSerializer(serializers.Serializer):
    decontamination_notes = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")
    mark_decontaminated = serializers.BooleanField(required=False, default=False)


# ---------------------------------------------------------------- Dietary

class DietTypeSerializer(serializers.ModelSerializer):
    class Meta:
        model = DietType
        fields = ("id", "code", "name", "description", "is_npo", "is_active")


class DietTypeInputSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=32)
    name = serializers.CharField(max_length=120)
    description = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")
    is_npo = serializers.BooleanField(required=False, default=False)


class DietOrderSerializer(serializers.ModelSerializer):
    diet_type_code = serializers.CharField(source="diet_type.code", read_only=True)
    diet_type_name = serializers.CharField(source="diet_type.name", read_only=True)
    is_npo = serializers.BooleanField(source="diet_type.is_npo", read_only=True)
    patient_uhid = serializers.CharField(source="patient.uhid", read_only=True)
    patient_name = serializers.CharField(source="patient.name", read_only=True)
    admission_number = serializers.CharField(source="admission.encounter.number", read_only=True)

    class Meta:
        model = DietOrder
        fields = (
            "id", "admission_id", "admission_number", "patient_id", "patient_uhid", "patient_name",
            "diet_type_id", "diet_type_code", "diet_type_name", "is_npo",
            "allergies_note", "meal_notes", "status", "ordered_at", "stopped_at",
        )


class DietOrderInputSerializer(serializers.Serializer):
    admission_id = serializers.UUIDField()
    diet_type_id = serializers.UUIDField()
    allergies_note = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")
    meal_notes = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class KitchenMealRowSerializer(serializers.Serializer):
    diet_order_id = serializers.UUIDField()
    admission_id = serializers.UUIDField()
    admission_number = serializers.CharField()
    patient_id = serializers.UUIDField()
    patient_uhid = serializers.CharField()
    patient_name = serializers.CharField()
    ward_id = serializers.UUIDField(allow_null=True)
    ward_name = serializers.CharField()
    bed_code = serializers.CharField()
    diet_type_id = serializers.UUIDField()
    diet_type_code = serializers.CharField()
    diet_type_name = serializers.CharField()
    is_npo = serializers.BooleanField()
    allergies_note = serializers.CharField()
    meal_notes = serializers.CharField()
    meal_date = serializers.DateField()
    meal_slot = serializers.ChoiceField(choices=MealDelivery.MealSlot.choices)
    delivery_id = serializers.UUIDField(allow_null=True)
    delivery_status = serializers.ChoiceField(choices=MealDelivery.Status.choices)
    delivered_at = serializers.DateTimeField(allow_null=True)
    delivery_notes = serializers.CharField()


class MealDeliveryInputSerializer(serializers.Serializer):
    diet_order_id = serializers.UUIDField()
    meal_date = serializers.DateField(required=False)
    meal_slot = serializers.ChoiceField(choices=MealDelivery.MealSlot.choices)
    delivery_status = serializers.ChoiceField(choices=[("delivered", "Delivered"), ("skipped", "Skipped")], default="delivered")
    notes = serializers.CharField(max_length=250, required=False, allow_blank=True, default="")


class MealDeliverySerializer(serializers.ModelSerializer):
    class Meta:
        model = MealDelivery
        fields = ("id", "diet_order_id", "meal_date", "meal_slot", "status", "delivered_at", "notes")


# ---------------------------------------------------------------- Housekeeping & Laundry

class CleaningTaskSerializer(serializers.ModelSerializer):
    bed_code = serializers.CharField(source="bed.code", default="", read_only=True)
    ward_name = serializers.CharField(source="ward.name", default="", read_only=True)
    assigned_to_name = serializers.CharField(source="assigned_to.staff_profile.full_name", default="", read_only=True)

    class Meta:
        model = CleaningTask
        fields = (
            "id", "task_number", "bed_id", "bed_code", "ward_id", "ward_name", "area_name",
            "priority", "status", "source", "assigned_to_id", "assigned_to_name",
            "started_at", "completed_at", "verified_at", "notes", "created_at",
        )


class CleaningTaskInputSerializer(serializers.Serializer):
    area_name = serializers.CharField(max_length=160, required=False, allow_blank=True, default="")
    bed_id = serializers.UUIDField(required=False, allow_null=True)
    ward_id = serializers.UUIDField(required=False, allow_null=True)
    priority = serializers.ChoiceField(choices=CleaningTask.Priority.choices, default=CleaningTask.Priority.ROUTINE)
    assigned_to_id = serializers.IntegerField(required=False, allow_null=True)
    notes = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class CleaningTaskTransitionSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=[
        ("in_progress", "In progress"),
        ("completed", "Completed"),
        ("verified", "Verified"),
    ])
    assigned_to_id = serializers.IntegerField(required=False, allow_null=True)
    notes = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class LaundryBatchSerializer(serializers.ModelSerializer):
    ward_name = serializers.CharField(source="ward.name", default="", read_only=True)
    department_name = serializers.CharField(source="department.name", default="", read_only=True)

    class Meta:
        model = LaundryBatch
        fields = (
            "id", "batch_number", "ward_id", "ward_name", "department_id", "department_name",
            "item_description", "sent_count", "returned_count", "status",
            "sent_at", "washed_at", "returned_at", "notes",
        )


class LaundryBatchInputSerializer(serializers.Serializer):
    ward_id = serializers.UUIDField(required=False, allow_null=True)
    department_id = serializers.IntegerField(required=False, allow_null=True)
    item_description = serializers.CharField(max_length=250)
    sent_count = serializers.IntegerField(min_value=1)
    notes = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class LaundryBatchTransitionSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=[("washed", "Washed"), ("returned", "Returned")])
    returned_count = serializers.IntegerField(min_value=0, required=False, allow_null=True)
    notes = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


# ---------------------------------------------------------------- Ambulance

class AmbulanceVehicleSerializer(serializers.ModelSerializer):
    class Meta:
        model = AmbulanceVehicle
        fields = ("id", "code", "plate_number", "vehicle_type", "is_active")


class AmbulanceVehicleInputSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=32)
    plate_number = serializers.CharField(max_length=32)
    vehicle_type = serializers.ChoiceField(choices=AmbulanceVehicle.VehicleType.choices, default=AmbulanceVehicle.VehicleType.BLS)


class AmbulanceTripSerializer(serializers.ModelSerializer):
    vehicle_code = serializers.CharField(source="vehicle.code", read_only=True)
    plate_number = serializers.CharField(source="vehicle.plate_number", read_only=True)
    patient_uhid = serializers.CharField(source="patient.uhid", default="", read_only=True)
    patient_name = serializers.CharField(source="patient.name", default="", read_only=True)

    class Meta:
        model = AmbulanceTrip
        fields = (
            "id", "trip_number", "vehicle_id", "vehicle_code", "plate_number",
            "patient_id", "patient_uhid", "patient_name",
            "pickup_location", "drop_location", "crew_notes",
            "start_odometer", "end_odometer", "status",
            "dispatched_at", "en_route_at", "completed_at", "cancelled_at", "cancel_reason",
        )


class AmbulanceTripInputSerializer(serializers.Serializer):
    vehicle_id = serializers.UUIDField()
    patient_id = serializers.UUIDField(required=False, allow_null=True)
    pickup_location = serializers.CharField(max_length=200)
    drop_location = serializers.CharField(max_length=200)
    crew_notes = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")
    start_odometer = serializers.IntegerField(min_value=0)


class AmbulanceTripActionInputSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=[("en_route", "En route"), ("complete", "Complete"), ("cancel", "Cancel")])
    end_odometer = serializers.IntegerField(min_value=0, required=False, allow_null=True)
    reason = serializers.CharField(max_length=250, required=False, allow_blank=True, default="")


# ---------------------------------------------------------------- Biomedical

class EquipmentAssetSerializer(serializers.ModelSerializer):
    department_name = serializers.CharField(source="department.name", default="", read_only=True)
    ward_name = serializers.CharField(source="ward.name", default="", read_only=True)

    class Meta:
        model = EquipmentAsset
        fields = (
            "id", "asset_tag", "serial_number", "name", "manufacturer", "model_name", "vendor_name",
            "department_id", "department_name", "ward_id", "ward_name",
            "warranty_expiry", "calibration_due_date", "status",
        )


class EquipmentAssetInputSerializer(serializers.Serializer):
    asset_tag = serializers.CharField(max_length=40)
    name = serializers.CharField(max_length=200)
    serial_number = serializers.CharField(max_length=80, required=False, allow_blank=True, default="")
    manufacturer = serializers.CharField(max_length=160, required=False, allow_blank=True, default="")
    model_name = serializers.CharField(max_length=160, required=False, allow_blank=True, default="")
    vendor_name = serializers.CharField(max_length=160, required=False, allow_blank=True, default="")
    department_id = serializers.IntegerField(required=False, allow_null=True)
    ward_id = serializers.UUIDField(required=False, allow_null=True)
    warranty_expiry = serializers.DateField(required=False, allow_null=True)
    calibration_due_date = serializers.DateField(required=False, allow_null=True)


class MaintenanceScheduleSerializer(serializers.ModelSerializer):
    asset_tag = serializers.CharField(source="asset.asset_tag", read_only=True)
    asset_name = serializers.CharField(source="asset.name", read_only=True)

    class Meta:
        model = MaintenanceSchedule
        fields = ("id", "asset_id", "asset_tag", "asset_name", "title", "interval_days", "last_performed_on", "next_due_on", "is_active")


class MaintenanceScheduleInputSerializer(serializers.Serializer):
    asset_id = serializers.UUIDField()
    title = serializers.CharField(max_length=160)
    interval_days = serializers.IntegerField(min_value=1)
    next_due_on = serializers.DateField()
    last_performed_on = serializers.DateField(required=False, allow_null=True)


class CompleteMaintenanceInputSerializer(serializers.Serializer):
    performed_on = serializers.DateField(required=False, allow_null=True)


class BreakdownTicketSerializer(serializers.ModelSerializer):
    asset_tag = serializers.CharField(source="asset.asset_tag", read_only=True)
    asset_name = serializers.CharField(source="asset.name", read_only=True)
    assigned_to_name = serializers.CharField(source="assigned_to.staff_profile.full_name", default="", read_only=True)

    class Meta:
        model = BreakdownTicket
        fields = (
            "id", "ticket_number", "asset_id", "asset_tag", "asset_name",
            "reported_issue", "priority", "status", "assigned_to_id", "assigned_to_name",
            "assigned_at", "resolved_at", "resolution_notes", "parts_cost_note", "created_at",
        )


class OpenBreakdownInputSerializer(serializers.Serializer):
    asset_id = serializers.UUIDField()
    reported_issue = serializers.CharField()
    priority = serializers.ChoiceField(choices=BreakdownTicket.Priority.choices, default=BreakdownTicket.Priority.MEDIUM)
    mark_asset_down = serializers.BooleanField(required=False, default=False)


class BreakdownActionSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=[("assign", "Assign"), ("resolve", "Resolve")])
    assigned_to_id = serializers.IntegerField(required=False, allow_null=True)
    resolution_notes = serializers.CharField(required=False, allow_blank=True, default="")
    parts_cost_note = serializers.CharField(max_length=250, required=False, allow_blank=True, default="")


# ---------------------------------------------------------------- MRD

class RecordFolderSerializer(serializers.ModelSerializer):
    patient_uhid = serializers.CharField(source="patient.uhid", read_only=True)
    patient_name = serializers.CharField(source="patient.name", read_only=True)
    is_overdue = serializers.SerializerMethodField()

    class Meta:
        model = RecordFolder
        fields = (
            "id", "folder_number", "patient_id", "patient_uhid", "patient_name",
            "current_location", "status", "borrowed_by_id", "borrowed_by_name",
            "borrowed_at", "due_back_at", "is_overdue",
        )

    def get_is_overdue(self, obj) -> bool:
        return bool(
            obj.status == RecordFolder.Status.BORROWED
            and obj.due_back_at is not None
            and obj.due_back_at < timezone.now()
        )


class RecordFolderInputSerializer(serializers.Serializer):
    patient_id = serializers.UUIDField()
    current_location = serializers.CharField(max_length=160)


class BorrowFolderInputSerializer(serializers.Serializer):
    due_back_at = serializers.DateTimeField()
    current_location = serializers.CharField(max_length=160, required=False, allow_blank=True, default="")
    borrowed_by_name = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")


class ReturnFolderInputSerializer(serializers.Serializer):
    current_location = serializers.CharField(max_length=160, required=False, allow_blank=True, default="")


class IcdCodeInputSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=24)
    description = serializers.CharField(max_length=250, required=False, allow_blank=True, default="")


class CodingReviewSerializer(serializers.ModelSerializer):
    encounter_number = serializers.CharField(source="encounter.number", read_only=True)
    patient_uhid = serializers.CharField(source="patient.uhid", read_only=True)
    patient_name = serializers.CharField(source="patient.name", read_only=True)
    icd_codes = IcdCodeInputSerializer(many=True, read_only=True)

    class Meta:
        model = CodingReview
        fields = (
            "id", "encounter_id", "encounter_number", "patient_id", "patient_uhid", "patient_name",
            "icd_codes", "status", "notes", "signed_off_at",
        )


class CodingReviewInputSerializer(serializers.Serializer):
    encounter_id = serializers.IntegerField(min_value=1)
    icd_codes = IcdCodeInputSerializer(many=True)
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    sign_off = serializers.BooleanField(required=False, default=False)


class BirthRegisterSerializer(serializers.ModelSerializer):
    mother_uhid = serializers.CharField(source="mother.uhid", default="", read_only=True)
    mother_name = serializers.CharField(source="mother.name", default="", read_only=True)

    class Meta:
        model = BirthRegister
        fields = (
            "id", "register_number", "mother_id", "mother_uhid", "mother_name", "admission_id",
            "newborn_name", "sex", "birth_datetime", "weight_grams", "delivery_type",
            "attendant_name", "notes", "corrects_id", "correction_reason", "created_at",
        )


class BirthRegisterInputSerializer(serializers.Serializer):
    mother_id = serializers.UUIDField(required=False, allow_null=True)
    admission_id = serializers.UUIDField(required=False, allow_null=True)
    newborn_name = serializers.CharField(max_length=160, required=False, allow_blank=True, default="")
    sex = serializers.CharField(max_length=16)
    birth_datetime = serializers.DateTimeField()
    weight_grams = serializers.IntegerField(min_value=100, required=False, allow_null=True)
    delivery_type = serializers.CharField(max_length=60, required=False, allow_blank=True, default="")
    attendant_name = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    corrects_id = serializers.UUIDField(required=False, allow_null=True)
    correction_reason = serializers.CharField(max_length=250, required=False, allow_blank=True, default="")


class DeathRegisterSerializer(serializers.ModelSerializer):
    patient_uhid = serializers.CharField(source="patient.uhid", default="", read_only=True)

    class Meta:
        model = DeathRegister
        fields = (
            "id", "register_number", "patient_id", "patient_uhid", "admission_id",
            "deceased_name", "sex", "death_datetime", "cause_of_death",
            "certifying_doctor_name", "notes", "corrects_id", "correction_reason", "created_at",
        )


class DeathRegisterInputSerializer(serializers.Serializer):
    patient_id = serializers.UUIDField(required=False, allow_null=True)
    admission_id = serializers.UUIDField(required=False, allow_null=True)
    deceased_name = serializers.CharField(max_length=160, required=False, allow_blank=True, default="")
    sex = serializers.CharField(max_length=16, required=False, allow_blank=True, default="")
    death_datetime = serializers.DateTimeField()
    cause_of_death = serializers.CharField(max_length=300)
    certifying_doctor_name = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    corrects_id = serializers.UUIDField(required=False, allow_null=True)
    correction_reason = serializers.CharField(max_length=250, required=False, allow_blank=True, default="")


# ---------------------------------------------------------------- Feedback

class FeedbackConfigSerializer(serializers.ModelSerializer):
    class Meta:
        model = FeedbackConfig
        fields = ("praise_sla_hours", "complaint_sla_hours", "grievance_sla_hours")


class FeedbackConfigInputSerializer(serializers.Serializer):
    praise_sla_hours = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    complaint_sla_hours = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    grievance_sla_hours = serializers.IntegerField(min_value=1, required=False, allow_null=True)


class FeedbackEntrySerializer(serializers.ModelSerializer):
    patient_uhid = serializers.CharField(source="patient.uhid", default="", read_only=True)
    patient_name = serializers.CharField(source="patient.name", default="", read_only=True)
    is_sla_breached = serializers.SerializerMethodField()

    class Meta:
        model = FeedbackEntry
        fields = (
            "id", "entry_number", "entry_type", "category", "patient_id", "patient_uhid", "patient_name",
            "submitter_name", "summary", "details", "sla_target_hours", "sla_due_at", "is_sla_breached",
            "status", "response_note", "resolved_at", "created_at",
        )

    def get_is_sla_breached(self, obj) -> bool:
        if obj.sla_due_at is None:
            return False
        if obj.status == FeedbackEntry.Status.RESOLVED:
            return bool(obj.resolved_at and obj.resolved_at > obj.sla_due_at)
        return timezone.now() > obj.sla_due_at


class FeedbackEntryInputSerializer(serializers.Serializer):
    entry_type = serializers.ChoiceField(choices=FeedbackEntry.EntryType.choices)
    category = serializers.CharField(max_length=80)
    patient_id = serializers.UUIDField(required=False, allow_null=True)
    submitter_name = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    summary = serializers.CharField(max_length=200)
    details = serializers.CharField(required=False, allow_blank=True, default="")
    sla_target_hours = serializers.IntegerField(min_value=1, required=False, allow_null=True)


class FeedbackUpdateInputSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=[
        ("in_review", "In review"),
        ("escalated", "Escalated"),
        ("resolved", "Resolved"),
    ])
    response_note = serializers.CharField(required=False, allow_blank=True, default="")
