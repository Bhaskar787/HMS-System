"""Transactional business rules for all 7 P3 support modules."""
from datetime import timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.charges.services import capture_charge
from apps.core.audit import record_security_event
from apps.core.models import Department, Facility, FacilityModule
from apps.core.modules import is_module_enabled
from apps.core.services import next_number
from apps.emr.models import Encounter
from apps.ipd.models import Admission, Bed, Ward
from apps.ot.models import Operation
from apps.patients.models import Patient
from apps.patients.selectors import visible_patient_queryset
from apps.stores.services import current_bs_fiscal_year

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
    SterilisationCycleTray,
    SteriliserMachine,
    TrayIssue,
)


class SupportError(Exception):
    """A support-service business rule refused the request."""


class SupportConflict(SupportError):
    """A concurrent update or state transition conflict occurred."""


def required(value, message: str) -> str:
    text = (value or "").strip()
    if not text:
        raise SupportError(message)
    return text


def hold_module(facility, module_code: str):
    """Prevent module switch-off from racing with an active transaction."""
    from apps.scheduling.services import _share_lock

    _share_lock(Facility, facility.pk)
    for pk in FacilityModule.objects.filter(facility=facility, module_id=module_code).values_list("pk", flat=True):
        _share_lock(FacilityModule, pk)
    if not is_module_enabled(facility, module_code):
        raise SupportError(f"The {module_code} module is switched off.")


def next_doc_number(facility, prefix: str) -> str:
    fy = current_bs_fiscal_year()
    seq = next_number(facility.code, prefix, fy)
    return f"{prefix}/{fy}/{seq:05d}"


def audit(request, user, facility, action: str, resource_type: str, resource_id, **metadata):
    record_security_event(
        request=request,
        actor=user,
        facility=facility,
        action=action,
        result="success",
        resource_type=resource_type,
        resource_id=resource_id,
        metadata=metadata,
    )


def _facility_patient(facility, patient_id) -> Patient:
    patient = visible_patient_queryset(facility).filter(pk=patient_id).first()
    if patient is None:
        raise SupportError("Patient not found at this facility.")
    return patient


# ---------------------------------------------------------------- CSSD

@transaction.atomic
def create_steriliser_machine(*, facility, code, name, machine_type, user, request=None) -> SteriliserMachine:
    hold_module(facility, "cssd")
    try:
        with transaction.atomic():
            row = SteriliserMachine.objects.create(
                facility=facility,
                code=required(code, "Enter a machine code."),
                name=required(name, "Enter a machine name."),
                machine_type=machine_type,
                created_by=user,
            )
    except IntegrityError:
        raise SupportConflict("A steriliser machine with this code already exists.") from None
    audit(request, user, facility, "cssd.machine.created", "steriliser_machine", row.pk, code=row.code)
    return row


@transaction.atomic
def create_instrument_tray(*, facility, code, name, department_id=None, item_summary="", user, request=None) -> InstrumentTray:
    hold_module(facility, "cssd")
    department = None
    if department_id is not None:
        department = Department.objects.filter(pk=department_id, facility=facility).first()
        if department is None:
            raise SupportError("Choose a department of this facility.")
    try:
        with transaction.atomic():
            row = InstrumentTray.objects.create(
                facility=facility,
                code=required(code, "Enter a tray code."),
                name=required(name, "Enter a tray name."),
                department=department,
                item_summary=(item_summary or "").strip(),
                status=InstrumentTray.Status.DIRTY,
                created_by=user,
            )
    except IntegrityError:
        raise SupportConflict("An instrument tray with this code already exists.") from None
    audit(request, user, facility, "cssd.tray.created", "instrument_tray", row.pk, code=row.code)
    return row


@transaction.atomic
def start_sterilisation_cycle(*, facility, machine_id, tray_ids, temperature_c=None, pressure_kpa=None, notes="", user, request=None) -> SterilisationCycle:
    hold_module(facility, "cssd")
    machine = SteriliserMachine.objects.select_for_update().filter(pk=machine_id, facility=facility, is_active=True).first()
    if machine is None:
        raise SupportError("Choose an active steriliser machine of this facility.")
    unique_ids = sorted({str(t) for t in tray_ids})
    if not unique_ids:
        raise SupportError("Select at least one tray to load into the cycle.")
    trays = list(InstrumentTray.objects.select_for_update().filter(facility=facility, pk__in=unique_ids).order_by("pk"))
    if len(trays) != len(unique_ids):
        raise SupportError("One or more trays were not found at this facility.")
    for tray in trays:
        if not tray.is_active or tray.status == InstrumentTray.Status.RETIRED:
            raise SupportConflict(f"Tray {tray.code} is retired or inactive.")
        if tray.status != InstrumentTray.Status.DIRTY:
            raise SupportConflict(f"Tray {tray.code} must be dirty before loading (currently {tray.get_status_display()}).")
    now = timezone.now()
    cycle = SterilisationCycle.objects.create(
        facility=facility,
        load_number=next_doc_number(facility, "CSSD"),
        machine=machine,
        started_at=now,
        temperature_c=temperature_c,
        pressure_kpa=pressure_kpa,
        notes=(notes or "").strip(),
        created_by=user,
    )
    for tray in trays:
        SterilisationCycleTray.objects.create(facility=facility, cycle=cycle, tray=tray, created_by=user)
        tray.status = InstrumentTray.Status.STERILISING
        tray.current_cycle = None
        tray.save(update_fields=["status", "current_cycle", "updated_at"])
    audit(request, user, facility, "cssd.cycle.started", "sterilisation_cycle", cycle.pk, load_number=cycle.load_number)
    return cycle


@transaction.atomic
def complete_sterilisation_cycle(*, facility, cycle_id, bi_result, ci_result, temperature_c=None, pressure_kpa=None, notes="", user, request=None) -> SterilisationCycle:
    hold_module(facility, "cssd")
    cycle = SterilisationCycle.objects.select_for_update().filter(pk=cycle_id, facility=facility).first()
    if cycle is None:
        raise SupportError("Sterilisation cycle not found.")
    if cycle.status != SterilisationCycle.Status.RUNNING:
        raise SupportConflict("This sterilisation cycle is already completed.")
    valid_results = (SterilisationCycle.IndicatorResult.PASS, SterilisationCycle.IndicatorResult.FAIL)
    if bi_result not in valid_results or ci_result not in valid_results:
        raise SupportError("Record both BI and CI indicator results as pass or fail.")
    now = timezone.now()
    passed = (bi_result == SterilisationCycle.IndicatorResult.PASS and ci_result == SterilisationCycle.IndicatorResult.PASS)
    cycle.bi_result = bi_result
    cycle.ci_result = ci_result
    cycle.status = SterilisationCycle.Status.PASSED if passed else SterilisationCycle.Status.FAILED
    cycle.completed_at = now
    if temperature_c is not None:
        cycle.temperature_c = temperature_c
    if pressure_kpa is not None:
        cycle.pressure_kpa = pressure_kpa
    if notes:
        cycle.notes = notes.strip()
    cycle.updated_by = user
    cycle.save()

    tray_ids = list(cycle.cycle_trays.values_list("tray_id", flat=True))
    trays = list(InstrumentTray.objects.select_for_update().filter(pk__in=tray_ids).order_by("pk"))
    for tray in trays:
        if passed:
            tray.status = InstrumentTray.Status.STERILE
            tray.current_cycle = cycle
        else:
            # Failed loads MUST block tray release and return trays to dirty!
            tray.status = InstrumentTray.Status.DIRTY
            tray.current_cycle = None
        tray.updated_by = user
        tray.save(update_fields=["status", "current_cycle", "updated_at", "updated_by"])
    audit(request, user, facility, "cssd.cycle.completed", "sterilisation_cycle", cycle.pk,
          load_number=cycle.load_number, status=cycle.status)
    return cycle


@transaction.atomic
def issue_tray(*, facility, tray_id, operation_id=None, admission_id=None, destination_label="", issued_to_name="", user, request=None) -> TrayIssue:
    hold_module(facility, "cssd")
    tray = InstrumentTray.objects.select_for_update(of=("self",)).select_related("current_cycle").filter(pk=tray_id, facility=facility).first()
    if tray is None:
        raise SupportError("Instrument tray not found.")
    if not tray.is_active or tray.status == InstrumentTray.Status.RETIRED:
        raise SupportConflict(f"Tray {tray.code} is retired or inactive.")
    if tray.status != InstrumentTray.Status.STERILE:
        raise SupportConflict(f"Tray {tray.code} cannot be issued while status is {tray.get_status_display()}.")
    cycle = tray.current_cycle
    if (
        cycle is None
        or cycle.status != SterilisationCycle.Status.PASSED
        or cycle.bi_result != SterilisationCycle.IndicatorResult.PASS
        or cycle.ci_result != SterilisationCycle.IndicatorResult.PASS
    ):
        raise SupportConflict(f"Tray {tray.code} has no passed sterilisation load and cannot be released.")
    if TrayIssue.objects.filter(tray=tray, status=TrayIssue.Status.ISSUED).exists():
        raise SupportConflict(f"Tray {tray.code} is already issued.")

    operation = None
    admission = None
    patient = None
    label = (destination_label or "").strip()
    if operation_id is not None:
        operation = Operation.objects.select_related("patient", "theatre").filter(pk=operation_id, facility=facility).first()
        if operation is None:
            raise SupportError("Choose an OT operation of this facility.")
        patient = operation.patient
        if not label:
            label = f"OT {operation.number} ({operation.theatre.name})"
    if admission_id is not None:
        admission = Admission.objects.select_related("patient", "encounter").filter(pk=admission_id, facility=facility).first()
        if admission is None:
            raise SupportError("Choose an inpatient admission of this facility.")
        if patient and patient.pk != admission.patient_id:
            raise SupportError("Operation and admission refer to different patients.")
        patient = admission.patient
        if not label:
            label = f"Ward IP {admission.encounter.number}"
    label = required(label, "Specify destination (OT operation, ward/admission, or area).")

    now = timezone.now()
    try:
        with transaction.atomic():
            issue = TrayIssue.objects.create(
                facility=facility,
                issue_number=next_doc_number(facility, "CSSD-ISS"),
                tray=tray,
                cycle=cycle,
                operation=operation,
                admission=admission,
                patient=patient,
                destination_label=label,
                issued_to_name=(issued_to_name or "").strip(),
                issued_at=now,
                status=TrayIssue.Status.ISSUED,
                created_by=user,
            )
    except IntegrityError:
        raise SupportConflict(f"Tray {tray.code} is already issued.") from None
    tray.status = InstrumentTray.Status.ISSUED
    tray.updated_by = user
    tray.save(update_fields=["status", "updated_at", "updated_by"])
    audit(request, user, facility, "cssd.tray.issued", "tray_issue", issue.pk,
          issue_number=issue.issue_number, tray_code=tray.code)
    return issue


@transaction.atomic
def return_tray(*, facility, issue_id, decontamination_notes="", mark_decontaminated=False, user, request=None) -> TrayIssue:
    hold_module(facility, "cssd")
    issue = TrayIssue.objects.select_for_update().filter(pk=issue_id, facility=facility).first()
    if issue is None:
        raise SupportError("Tray issue not found.")
    tray = InstrumentTray.objects.select_for_update().get(pk=issue.tray_id)
    now = timezone.now()
    if issue.status == TrayIssue.Status.ISSUED:
        issue.status = TrayIssue.Status.DECONTAMINATED if mark_decontaminated else TrayIssue.Status.RETURNED
        issue.returned_at = now
        if mark_decontaminated:
            issue.decontaminated_at = now
        issue.decontamination_notes = (decontamination_notes or "").strip()
        issue.updated_by = user
        issue.save()
        tray.status = InstrumentTray.Status.DIRTY
        tray.current_cycle = None
        tray.updated_by = user
        tray.save(update_fields=["status", "current_cycle", "updated_at", "updated_by"])
        audit(request, user, facility, "cssd.tray.returned", "tray_issue", issue.pk,
              issue_number=issue.issue_number, status=issue.status)
        return issue
    if issue.status == TrayIssue.Status.RETURNED and mark_decontaminated:
        issue.status = TrayIssue.Status.DECONTAMINATED
        issue.decontaminated_at = now
        issue.decontamination_notes = (decontamination_notes or "").strip()
        issue.updated_by = user
        issue.save()
        audit(request, user, facility, "cssd.tray.decontaminated", "tray_issue", issue.pk,
              issue_number=issue.issue_number)
        return issue
    raise SupportConflict(f"Tray issue is already {issue.get_status_display().lower()}.")


# ---------------------------------------------------------------- Dietary

@transaction.atomic
def create_diet_type(*, facility, code, name, description="", is_npo=False, user, request=None) -> DietType:
    hold_module(facility, "dietary")
    try:
        with transaction.atomic():
            row = DietType.objects.create(
                facility=facility,
                code=required(code, "Enter a diet code."),
                name=required(name, "Enter a diet name."),
                description=(description or "").strip(),
                is_npo=bool(is_npo),
                created_by=user,
            )
    except IntegrityError:
        raise SupportConflict("A diet type with this code already exists.") from None
    audit(request, user, facility, "dietary.type.created", "diet_type", row.pk, code=row.code)
    return row


@transaction.atomic
def place_diet_order(*, facility, admission_id, diet_type_id, allergies_note="", meal_notes="", user, request=None) -> DietOrder:
    hold_module(facility, "dietary")
    admission = Admission.objects.select_for_update().select_related("patient").filter(pk=admission_id, facility=facility).first()
    if admission is None:
        raise SupportError("Admission not found at this facility.")
    if admission.status != Admission.Status.ADMITTED:
        raise SupportConflict("Diet orders can only be placed for currently admitted patients.")
    diet_type = DietType.objects.filter(pk=diet_type_id, facility=facility, is_active=True).first()
    if diet_type is None:
        raise SupportError("Choose an active diet type of this facility.")
    now = timezone.now()
    DietOrder.objects.select_for_update().filter(
        admission=admission, status=DietOrder.Status.ACTIVE
    ).update(status=DietOrder.Status.SUPERSEDED, stopped_at=now, updated_by=user)
    order = DietOrder.objects.create(
        facility=facility,
        admission=admission,
        patient=admission.patient,
        diet_type=diet_type,
        allergies_note=(allergies_note or "").strip(),
        meal_notes=(meal_notes or "").strip(),
        status=DietOrder.Status.ACTIVE,
        ordered_at=now,
        created_by=user,
    )
    audit(request, user, facility, "dietary.order.placed", "diet_order", order.pk, diet_code=diet_type.code)
    return order


@transaction.atomic
def stop_diet_order(*, facility, order_id, user, request=None) -> DietOrder:
    hold_module(facility, "dietary")
    order = DietOrder.objects.select_for_update().filter(pk=order_id, facility=facility).first()
    if order is None:
        raise SupportError("Diet order not found.")
    if order.status != DietOrder.Status.ACTIVE:
        raise SupportConflict("Only an active diet order can be stopped.")
    order.status = DietOrder.Status.STOPPED
    order.stopped_at = timezone.now()
    order.updated_by = user
    order.save(update_fields=["status", "stopped_at", "updated_at", "updated_by"])
    audit(request, user, facility, "dietary.order.stopped", "diet_order", order.pk)
    return order


@transaction.atomic
def record_meal_delivery(*, facility, diet_order_id, meal_date, meal_slot, delivery_status="delivered", notes="", user, request=None) -> MealDelivery:
    hold_module(facility, "dietary")
    order = DietOrder.objects.select_for_update().filter(pk=diet_order_id, facility=facility).first()
    if order is None:
        raise SupportError("Diet order not found.")
    if order.status != DietOrder.Status.ACTIVE:
        raise SupportConflict("Meals can only be confirmed for active diet orders.")
    if meal_slot not in MealDelivery.MealSlot.values:
        raise SupportError("Choose a valid meal slot.")
    if delivery_status not in (MealDelivery.Status.DELIVERED, MealDelivery.Status.SKIPPED):
        raise SupportError("Delivery status must be delivered or skipped.")
    now = timezone.now()
    row, _ = MealDelivery.objects.update_or_create(
        diet_order=order,
        meal_date=meal_date,
        meal_slot=meal_slot,
        defaults={
            "tenant_id": facility.tenant_id,
            "facility": facility,
            "status": delivery_status,
            "delivered_at": now if delivery_status == MealDelivery.Status.DELIVERED else None,
            "delivered_by": user,
            "notes": (notes or "").strip(),
            "created_by": user,
            "updated_by": user,
        },
    )
    audit(request, user, facility, "dietary.meal.recorded", "meal_delivery", row.pk, slot=meal_slot, status=delivery_status)
    return row


# ---------------------------------------------------------------- Housekeeping & Laundry

@transaction.atomic
def create_vacated_bed_cleaning_task(*, bed: Bed, user=None, now=None, reason="") -> CleaningTask:
    """Auto-triggered inside IPD transaction when a bed moves to VACATED and housekeeping is enabled."""
    bed = Bed.objects.select_for_update(of=("self",)).select_related("facility", "room__ward").get(pk=bed.pk)
    facility = bed.facility
    existing = CleaningTask.objects.select_for_update().filter(
        facility=facility, bed=bed, status__in=CleaningTask.OPEN
    ).first()
    if existing is not None:
        return existing
    ward = bed.room.ward if bed.room_id else None
    area = f"{ward.name} / {bed.room.code} / Bed {bed.code}" if ward else f"Bed {bed.code}"
    task = CleaningTask.objects.create(
        facility=facility,
        task_number=next_doc_number(facility, "HK"),
        bed=bed,
        ward=ward,
        area_name=area,
        priority=CleaningTask.Priority.URGENT,
        status=CleaningTask.Status.PENDING,
        source=CleaningTask.Source.BED_VACATED,
        notes=(reason or "Bed vacated — cleaning required").strip()[:300],
        created_by=user,
    )
    return task


@transaction.atomic
def create_cleaning_task(*, facility, area_name="", bed_id=None, ward_id=None, priority="routine", assigned_to_id=None, notes="", user, request=None) -> CleaningTask:
    hold_module(facility, "housekeeping")
    bed = None
    ward = None
    if bed_id is not None:
        bed = Bed.objects.select_for_update(of=("self",)).select_related("room__ward").filter(pk=bed_id, facility=facility).first()
        if bed is None:
            raise SupportError("Choose a bed of this facility.")
        ward = bed.room.ward
        if CleaningTask.objects.select_for_update().filter(facility=facility, bed=bed, status__in=CleaningTask.OPEN).exists():
            raise SupportConflict(f"Bed {bed.code} already has an open cleaning task.")
        if not area_name.strip():
            area_name = f"{ward.name} / {bed.room.code} / Bed {bed.code}"
    elif ward_id is not None:
        ward = Ward.objects.filter(pk=ward_id, facility=facility).first()
        if ward is None:
            raise SupportError("Choose a ward of this facility.")
        if not area_name.strip():
            area_name = ward.name
    area = required(area_name, "Enter the area, room, or bed to clean.")
    if priority not in CleaningTask.Priority.values:
        raise SupportError("Choose a valid priority.")
    assigned_to = None
    if assigned_to_id is not None:
        from django.contrib.auth import get_user_model
        assigned_to = get_user_model().objects.filter(pk=assigned_to_id, is_active=True, staff_profile__facility=facility).first()
        if assigned_to is None:
            raise SupportError("Choose an active staff member of this facility.")
    task = CleaningTask.objects.create(
        facility=facility,
        task_number=next_doc_number(facility, "HK"),
        bed=bed,
        ward=ward,
        area_name=area,
        priority=priority,
        status=CleaningTask.Status.PENDING,
        source=CleaningTask.Source.MANUAL,
        assigned_to=assigned_to,
        notes=(notes or "").strip(),
        created_by=user,
    )
    audit(request, user, facility, "housekeeping.task.created", "cleaning_task", task.pk, number=task.task_number)
    return task


@transaction.atomic
def advance_cleaning_task(*, facility, task_id, target_status, assigned_to_id=None, notes="", user, request=None) -> CleaningTask:
    hold_module(facility, "housekeeping")
    task = CleaningTask.objects.select_for_update().filter(pk=task_id, facility=facility).first()
    if task is None:
        raise SupportError("Cleaning task not found.")
    allowed_next = {
        CleaningTask.Status.PENDING: CleaningTask.Status.IN_PROGRESS,
        CleaningTask.Status.IN_PROGRESS: CleaningTask.Status.COMPLETED,
        CleaningTask.Status.COMPLETED: CleaningTask.Status.VERIFIED,
    }
    if allowed_next.get(task.status) != target_status:
        raise SupportConflict(f"Cannot move task from {task.status} to {target_status}.")
    now = timezone.now()
    if assigned_to_id is not None:
        from django.contrib.auth import get_user_model
        assignee = get_user_model().objects.filter(pk=assigned_to_id, is_active=True, staff_profile__facility=facility).first()
        if assignee is None:
            raise SupportError("Choose an active staff member of this facility.")
        task.assigned_to = assignee
    if target_status == CleaningTask.Status.IN_PROGRESS:
        task.started_at = now
        if task.assigned_to is None:
            task.assigned_to = user
    elif target_status == CleaningTask.Status.COMPLETED:
        task.completed_at = now
    elif target_status == CleaningTask.Status.VERIFIED:
        task.verified_at = now
        task.verified_by = user
    if notes:
        task.notes = notes.strip()
    task.status = target_status
    task.updated_by = user
    task.save()
    audit(request, user, facility, f"housekeeping.task.{target_status}", "cleaning_task", task.pk, number=task.task_number)
    return task


@transaction.atomic
def create_laundry_batch(*, facility, item_description, sent_count, ward_id=None, department_id=None, notes="", user, request=None) -> LaundryBatch:
    hold_module(facility, "housekeeping")
    ward = None
    department = None
    if ward_id is not None:
        ward = Ward.objects.filter(pk=ward_id, facility=facility).first()
        if ward is None:
            raise SupportError("Choose a ward of this facility.")
    if department_id is not None:
        department = Department.objects.filter(pk=department_id, facility=facility).first()
        if department is None:
            raise SupportError("Choose a department of this facility.")
    if sent_count is None or int(sent_count) <= 0:
        raise SupportError("Sent linen count must be greater than zero.")
    batch = LaundryBatch.objects.create(
        facility=facility,
        batch_number=next_doc_number(facility, "LND"),
        ward=ward,
        department=department,
        item_description=required(item_description, "Describe the linen batch."),
        sent_count=int(sent_count),
        status=LaundryBatch.Status.SENT,
        sent_at=timezone.now(),
        notes=(notes or "").strip(),
        created_by=user,
    )
    audit(request, user, facility, "housekeeping.laundry.sent", "laundry_batch", batch.pk, number=batch.batch_number)
    return batch


@transaction.atomic
def advance_laundry_batch(*, facility, batch_id, target_status, returned_count=None, notes="", user, request=None) -> LaundryBatch:
    hold_module(facility, "housekeeping")
    batch = LaundryBatch.objects.select_for_update().filter(pk=batch_id, facility=facility).first()
    if batch is None:
        raise SupportError("Laundry batch not found.")
    allowed_next = {
        LaundryBatch.Status.SENT: LaundryBatch.Status.WASHED,
        LaundryBatch.Status.WASHED: LaundryBatch.Status.RETURNED,
    }
    if allowed_next.get(batch.status) != target_status:
        raise SupportConflict(f"Cannot move laundry batch from {batch.status} to {target_status}.")
    now = timezone.now()
    if target_status == LaundryBatch.Status.WASHED:
        batch.washed_at = now
    elif target_status == LaundryBatch.Status.RETURNED:
        count = batch.sent_count if returned_count is None else int(returned_count)
        if count < 0 or count > batch.sent_count:
            raise SupportError("Returned count must be between 0 and sent count.")
        batch.returned_count = count
        batch.returned_at = now
    if notes:
        batch.notes = notes.strip()
    batch.status = target_status
    batch.updated_by = user
    batch.save()
    audit(request, user, facility, f"housekeeping.laundry.{target_status}", "laundry_batch", batch.pk, number=batch.batch_number)
    return batch


# ---------------------------------------------------------------- Ambulance & Transport

@transaction.atomic
def create_ambulance_vehicle(*, facility, code, plate_number, vehicle_type="bls", user, request=None) -> AmbulanceVehicle:
    hold_module(facility, "ambulance")
    if vehicle_type not in AmbulanceVehicle.VehicleType.values:
        raise SupportError("Choose BLS or ALS ambulance type.")
    try:
        with transaction.atomic():
            row = AmbulanceVehicle.objects.create(
                facility=facility,
                code=required(code, "Enter vehicle code."),
                plate_number=required(plate_number, "Enter plate number."),
                vehicle_type=vehicle_type,
                created_by=user,
            )
    except IntegrityError:
        raise SupportConflict("An ambulance with this code or plate number already exists.") from None
    audit(request, user, facility, "ambulance.vehicle.created", "ambulance_vehicle", row.pk, code=row.code)
    return row


@transaction.atomic
def dispatch_ambulance_trip(*, facility, vehicle_id, pickup_location, drop_location, start_odometer, patient_id=None, crew_notes="", user, request=None) -> AmbulanceTrip:
    hold_module(facility, "ambulance")
    vehicle = AmbulanceVehicle.objects.select_for_update().filter(pk=vehicle_id, facility=facility, is_active=True).first()
    if vehicle is None:
        raise SupportError("Choose an active ambulance of this facility.")
    if AmbulanceTrip.objects.filter(vehicle=vehicle, status__in=AmbulanceTrip.ACTIVE).exists():
        raise SupportConflict(f"Ambulance {vehicle.code} is already on an active trip.")
    patient = _facility_patient(facility, patient_id) if patient_id else None
    if start_odometer is None or int(start_odometer) < 0:
        raise SupportError("Enter a valid start odometer reading.")
    now = timezone.now()
    try:
        with transaction.atomic():
            trip = AmbulanceTrip.objects.create(
                facility=facility,
                trip_number=next_doc_number(facility, "AMB"),
                vehicle=vehicle,
                patient=patient,
                pickup_location=required(pickup_location, "Enter pickup location."),
                drop_location=required(drop_location, "Enter drop location."),
                crew_notes=(crew_notes or "").strip(),
                start_odometer=int(start_odometer),
                status=AmbulanceTrip.Status.DISPATCHED,
                dispatched_at=now,
                created_by=user,
            )
    except IntegrityError:
        raise SupportConflict(f"Ambulance {vehicle.code} is already on an active trip.") from None
    audit(request, user, facility, "ambulance.trip.dispatched", "ambulance_trip", trip.pk, trip_number=trip.trip_number)
    return trip


@transaction.atomic
def update_ambulance_trip(*, facility, trip_id, action, end_odometer=None, reason="", user, request=None) -> AmbulanceTrip:
    hold_module(facility, "ambulance")
    trip = AmbulanceTrip.objects.select_for_update(of=("self",)).select_related("patient", "vehicle").filter(pk=trip_id, facility=facility).first()
    if trip is None:
        raise SupportError("Ambulance trip not found.")
    now = timezone.now()
    if action == "en_route":
        if trip.status != AmbulanceTrip.Status.DISPATCHED:
            raise SupportConflict("Only dispatched trips can be marked en route.")
        trip.status = AmbulanceTrip.Status.EN_ROUTE
        trip.en_route_at = now
    elif action == "complete":
        if trip.status not in AmbulanceTrip.ACTIVE:
            raise SupportConflict("Only active trips can be completed.")
        if end_odometer is None or int(end_odometer) < trip.start_odometer:
            raise SupportError("End odometer must be greater than or equal to start odometer.")
        trip.end_odometer = int(end_odometer)
        trip.status = AmbulanceTrip.Status.COMPLETED
        trip.completed_at = now
        if trip.patient is not None:
            capture_charge(
                facility=facility,
                patient=trip.patient,
                source_module="ambulance",
                source_type="ambulance_trip",
                source_id=trip.pk,
                service_code="AMB-TRIP",
                description=f"Ambulance trip {trip.trip_number}",
                quantity=Decimal("1"),
                unit_price=None,
                occurred_at=now,
            )
    elif action == "cancel":
        if trip.status not in AmbulanceTrip.ACTIVE:
            raise SupportConflict("Only active trips can be cancelled.")
        trip.status = AmbulanceTrip.Status.CANCELLED
        trip.cancelled_at = now
        trip.cancel_reason = required(reason, "Give a reason for cancelling this trip.")
    else:
        raise SupportError("Invalid trip action.")
    trip.updated_by = user
    trip.save()
    audit(request, user, facility, f"ambulance.trip.{trip.status}", "ambulance_trip", trip.pk, trip_number=trip.trip_number)
    return trip


# ---------------------------------------------------------------- Biomedical Assets

@transaction.atomic
def create_equipment_asset(*, facility, asset_tag, name, serial_number="", manufacturer="", model_name="", vendor_name="", department_id=None, ward_id=None, warranty_expiry=None, calibration_due_date=None, user, request=None) -> EquipmentAsset:
    hold_module(facility, "biomedical")
    department = None
    ward = None
    if department_id is not None:
        department = Department.objects.filter(pk=department_id, facility=facility).first()
        if department is None:
            raise SupportError("Choose a department of this facility.")
    if ward_id is not None:
        ward = Ward.objects.filter(pk=ward_id, facility=facility).first()
        if ward is None:
            raise SupportError("Choose a ward of this facility.")
    try:
        with transaction.atomic():
            asset = EquipmentAsset.objects.create(
                facility=facility,
                asset_tag=required(asset_tag, "Enter an asset tag."),
                name=required(name, "Enter an equipment name."),
                serial_number=(serial_number or "").strip(),
                manufacturer=(manufacturer or "").strip(),
                model_name=(model_name or "").strip(),
                vendor_name=(vendor_name or "").strip(),
                department=department,
                ward=ward,
                warranty_expiry=warranty_expiry,
                calibration_due_date=calibration_due_date,
                created_by=user,
            )
    except IntegrityError:
        raise SupportConflict("An asset with this tag already exists.") from None
    audit(request, user, facility, "biomedical.asset.created", "equipment_asset", asset.pk, asset_tag=asset.asset_tag)
    return asset


@transaction.atomic
def create_maintenance_schedule(*, facility, asset_id, title, interval_days, next_due_on, last_performed_on=None, user, request=None) -> MaintenanceSchedule:
    hold_module(facility, "biomedical")
    asset = EquipmentAsset.objects.select_for_update().filter(pk=asset_id, facility=facility).first()
    if asset is None:
        raise SupportError("Equipment asset not found.")
    if asset.status == EquipmentAsset.Status.RETIRED:
        raise SupportConflict("Cannot schedule maintenance for retired equipment.")
    if int(interval_days) <= 0:
        raise SupportError("Interval days must be greater than zero.")
    row = MaintenanceSchedule.objects.create(
        facility=facility,
        asset=asset,
        title=required(title, "Enter maintenance title."),
        interval_days=int(interval_days),
        last_performed_on=last_performed_on,
        next_due_on=next_due_on,
        created_by=user,
    )
    audit(request, user, facility, "biomedical.pm.created", "maintenance_schedule", row.pk, asset_tag=asset.asset_tag)
    return row


@transaction.atomic
def complete_maintenance_schedule(*, facility, schedule_id, performed_on=None, user, request=None) -> MaintenanceSchedule:
    hold_module(facility, "biomedical")
    row = MaintenanceSchedule.objects.select_for_update().select_related("asset").filter(pk=schedule_id, facility=facility).first()
    if row is None:
        raise SupportError("Maintenance schedule not found.")
    done_date = performed_on or timezone.localdate()
    row.last_performed_on = done_date
    row.next_due_on = done_date + timedelta(days=row.interval_days)
    row.updated_by = user
    row.save(update_fields=["last_performed_on", "next_due_on", "updated_at", "updated_by"])
    audit(request, user, facility, "biomedical.pm.completed", "maintenance_schedule", row.pk, next_due_on=str(row.next_due_on))
    return row


@transaction.atomic
def open_breakdown_ticket(*, facility, asset_id, reported_issue, priority="medium", mark_asset_down=False, user, request=None) -> BreakdownTicket:
    hold_module(facility, "biomedical")
    asset = EquipmentAsset.objects.select_for_update().filter(pk=asset_id, facility=facility).first()
    if asset is None:
        raise SupportError("Equipment asset not found.")
    if asset.status == EquipmentAsset.Status.RETIRED:
        raise SupportConflict("Cannot open a breakdown ticket for retired equipment.")
    if priority not in BreakdownTicket.Priority.values:
        raise SupportError("Choose a valid priority.")
    ticket = BreakdownTicket.objects.create(
        facility=facility,
        ticket_number=next_doc_number(facility, "BMD"),
        asset=asset,
        reported_issue=required(reported_issue, "Describe the reported equipment issue."),
        priority=priority,
        status=BreakdownTicket.Status.OPEN,
        created_by=user,
    )
    if mark_asset_down or priority == BreakdownTicket.Priority.CRITICAL:
        asset.status = EquipmentAsset.Status.DOWN
        asset.updated_by = user
        asset.save(update_fields=["status", "updated_at", "updated_by"])
    audit(request, user, facility, "biomedical.ticket.opened", "breakdown_ticket", ticket.pk, number=ticket.ticket_number)
    return ticket


@transaction.atomic
def update_breakdown_ticket(*, facility, ticket_id, action, assigned_to_id=None, resolution_notes="", parts_cost_note="", user, request=None) -> BreakdownTicket:
    hold_module(facility, "biomedical")
    ticket = BreakdownTicket.objects.select_for_update().select_related("asset").filter(pk=ticket_id, facility=facility).first()
    if ticket is None:
        raise SupportError("Breakdown ticket not found.")
    asset = EquipmentAsset.objects.select_for_update().get(pk=ticket.asset_id)
    now = timezone.now()
    if action == "assign":
        if ticket.status == BreakdownTicket.Status.RESOLVED:
            raise SupportConflict("Resolved tickets cannot be reassigned.")
        assignee = user
        if assigned_to_id is not None:
            from django.contrib.auth import get_user_model
            assignee = get_user_model().objects.filter(pk=assigned_to_id, is_active=True, staff_profile__facility=facility).first()
            if assignee is None:
                raise SupportError("Choose an active staff member of this facility.")
        ticket.assigned_to = assignee
        ticket.assigned_at = now
        ticket.status = BreakdownTicket.Status.ASSIGNED
        if asset.status == EquipmentAsset.Status.OPERATIONAL:
            asset.status = EquipmentAsset.Status.MAINTENANCE
            asset.save(update_fields=["status", "updated_at"])
    elif action == "resolve":
        if ticket.status == BreakdownTicket.Status.RESOLVED:
            raise SupportConflict("This ticket is already resolved.")
        ticket.status = BreakdownTicket.Status.RESOLVED
        ticket.resolved_at = now
        ticket.resolution_notes = required(resolution_notes, "Enter resolution notes.")
        ticket.parts_cost_note = (parts_cost_note or "").strip()
        if not BreakdownTicket.objects.filter(asset=asset, status__in=BreakdownTicket.OPEN).exclude(pk=ticket.pk).exists():
            if asset.status in (EquipmentAsset.Status.DOWN, EquipmentAsset.Status.MAINTENANCE):
                asset.status = EquipmentAsset.Status.OPERATIONAL
                asset.save(update_fields=["status", "updated_at"])
    else:
        raise SupportError("Invalid breakdown ticket action.")
    ticket.updated_by = user
    ticket.save()
    audit(request, user, facility, f"biomedical.ticket.{ticket.status}", "breakdown_ticket", ticket.pk, number=ticket.ticket_number)
    return ticket


# ---------------------------------------------------------------- MRD

@transaction.atomic
def create_record_folder(*, facility, patient_id, current_location, user, request=None) -> RecordFolder:
    hold_module(facility, "mrd")
    patient = _facility_patient(facility, patient_id)
    try:
        with transaction.atomic():
            folder = RecordFolder.objects.create(
                facility=facility,
                folder_number=next_doc_number(facility, "MRD"),
                patient=patient,
                current_location=required(current_location, "Enter the MRD shelf or location."),
                status=RecordFolder.Status.IN_MRD,
                created_by=user,
            )
    except IntegrityError:
        raise SupportConflict("This patient already has an MRD record folder at this facility.") from None
    audit(request, user, facility, "mrd.folder.created", "record_folder", folder.pk, number=folder.folder_number)
    return folder


@transaction.atomic
def borrow_record_folder(*, facility, folder_id, due_back_at, current_location="", borrowed_by_name="", user, request=None) -> RecordFolder:
    hold_module(facility, "mrd")
    folder = RecordFolder.objects.select_for_update().filter(pk=folder_id, facility=facility).first()
    if folder is None:
        raise SupportError("Record folder not found.")
    if folder.status == RecordFolder.Status.BORROWED:
        raise SupportConflict(f"Folder {folder.folder_number} is already borrowed.")
    now = timezone.now()
    if due_back_at is None or due_back_at <= now:
        raise SupportError("Provide a future due-back date/time.")
    folder.status = RecordFolder.Status.BORROWED
    folder.borrowed_by = user
    folder.borrowed_by_name = (borrowed_by_name or user.get_username()).strip()
    folder.borrowed_at = now
    folder.due_back_at = due_back_at
    if current_location.strip():
        folder.current_location = current_location.strip()
    folder.updated_by = user
    folder.save()
    audit(request, user, facility, "mrd.folder.borrowed", "record_folder", folder.pk, number=folder.folder_number)
    return folder


@transaction.atomic
def return_record_folder(*, facility, folder_id, current_location="", user, request=None) -> RecordFolder:
    hold_module(facility, "mrd")
    folder = RecordFolder.objects.select_for_update().filter(pk=folder_id, facility=facility).first()
    if folder is None:
        raise SupportError("Record folder not found.")
    if folder.status != RecordFolder.Status.BORROWED:
        raise SupportConflict(f"Folder {folder.folder_number} is not currently borrowed.")
    folder.status = RecordFolder.Status.IN_MRD
    folder.borrowed_by = None
    folder.borrowed_by_name = ""
    folder.borrowed_at = None
    folder.due_back_at = None
    if current_location.strip():
        folder.current_location = current_location.strip()
    folder.updated_by = user
    folder.save()
    audit(request, user, facility, "mrd.folder.returned", "record_folder", folder.pk, number=folder.folder_number)
    return folder


@transaction.atomic
def save_coding_review(*, facility, encounter_id, icd_codes, notes="", sign_off=False, user, request=None) -> CodingReview:
    hold_module(facility, "mrd")
    encounter = Encounter.objects.select_related("patient").filter(pk=encounter_id, facility=facility).first()
    if encounter is None:
        raise SupportError("Encounter not found at this facility.")
    if encounter.status != Encounter.Status.COMPLETED:
        raise SupportConflict("ICD coding review is only allowed on closed (completed) encounters.")
    if not isinstance(icd_codes, list):
        raise SupportError("ICD codes must be a list.")
    cleaned = []
    for entry in icd_codes:
        if isinstance(entry, dict) and (entry.get("code") or "").strip():
            cleaned.append({
                "code": entry["code"].strip().upper(),
                "description": (entry.get("description") or "").strip(),
            })
        elif isinstance(entry, str) and entry.strip():
            cleaned.append({"code": entry.strip().upper(), "description": ""})
    review = CodingReview.objects.select_for_update().filter(facility=facility, encounter=encounter).first()
    if review is not None and review.status == CodingReview.Status.SIGNED_OFF:
        raise SupportConflict("This coding review is already signed off.")
    if sign_off and not cleaned:
        raise SupportError("Add at least one ICD code before signing off.")
    now = timezone.now()
    if review is None:
        review = CodingReview.objects.create(
            facility=facility,
            encounter=encounter,
            patient=encounter.patient,
            icd_codes=cleaned,
            notes=(notes or "").strip(),
            status=CodingReview.Status.SIGNED_OFF if sign_off else CodingReview.Status.PENDING,
            signed_off_by=user if sign_off else None,
            signed_off_at=now if sign_off else None,
            created_by=user,
        )
    else:
        review.icd_codes = cleaned
        review.notes = (notes or "").strip()
        if sign_off:
            review.status = CodingReview.Status.SIGNED_OFF
            review.signed_off_by = user
            review.signed_off_at = now
        review.updated_by = user
        review.save()
    audit(request, user, facility, f"mrd.coding.{review.status}", "coding_review", review.pk)
    return review


@transaction.atomic
def create_birth_register(*, facility, sex, birth_datetime, mother_id=None, admission_id=None, newborn_name="", weight_grams=None, delivery_type="", attendant_name="", notes="", corrects_id=None, correction_reason="", user, request=None) -> BirthRegister:
    hold_module(facility, "mrd")
    mother = _facility_patient(facility, mother_id) if mother_id else None
    admission = None
    if admission_id is not None:
        admission = Admission.objects.select_related("patient").filter(pk=admission_id, facility=facility).first()
        if admission is None:
            raise SupportError("Admission not found at this facility.")
        if mother is None:
            mother = admission.patient
    corrects = None
    if corrects_id is not None:
        corrects = BirthRegister.objects.select_for_update().filter(pk=corrects_id, facility=facility).first()
        if corrects is None:
            raise SupportError("Original birth register entry not found.")
        if corrects.corrections.exists():
            raise SupportConflict("This birth register entry was already corrected.")
        correction_reason = required(correction_reason, "Provide a reason for correcting the birth register.")
    try:
        with transaction.atomic():
            row = BirthRegister.objects.create(
                facility=facility,
                register_number=next_doc_number(facility, "BIRTH"),
                mother=mother,
                admission=admission,
                newborn_name=(newborn_name or "").strip(),
                sex=required(sex, "Enter newborn sex."),
                birth_datetime=birth_datetime,
                weight_grams=weight_grams,
                delivery_type=(delivery_type or "").strip(),
                attendant_name=(attendant_name or "").strip(),
                notes=(notes or "").strip(),
                corrects=corrects,
                correction_reason=(correction_reason or "").strip(),
                created_by=user,
            )
    except IntegrityError:
        raise SupportConflict("This birth register entry was already corrected.") from None
    audit(request, user, facility, "mrd.birth_register.recorded", "birth_register", row.pk, number=row.register_number)
    return row


@transaction.atomic
def create_death_register(*, facility, deceased_name="", death_datetime, cause_of_death, patient_id=None, admission_id=None, sex="", certifying_doctor_name="", notes="", corrects_id=None, correction_reason="", user, request=None) -> DeathRegister:
    hold_module(facility, "mrd")
    patient = _facility_patient(facility, patient_id) if patient_id else None
    admission = None
    if admission_id is not None:
        admission = Admission.objects.select_related("patient").filter(pk=admission_id, facility=facility).first()
        if admission is None:
            raise SupportError("Admission not found at this facility.")
        if patient is None:
            patient = admission.patient
    if patient is not None and not (deceased_name or "").strip():
        deceased_name = patient.name
        sex = sex or patient.sex
    corrects = None
    if corrects_id is not None:
        corrects = DeathRegister.objects.select_for_update().filter(pk=corrects_id, facility=facility).first()
        if corrects is None:
            raise SupportError("Original death register entry not found.")
        if corrects.corrections.exists():
            raise SupportConflict("This death register entry was already corrected.")
        correction_reason = required(correction_reason, "Provide a reason for correcting the death register.")
    try:
        with transaction.atomic():
            row = DeathRegister.objects.create(
                facility=facility,
                register_number=next_doc_number(facility, "DEATH"),
                patient=patient,
                admission=admission,
                deceased_name=required(deceased_name, "Enter deceased name."),
                sex=(sex or "").strip(),
                death_datetime=death_datetime,
                cause_of_death=required(cause_of_death, "Enter cause of death."),
                certifying_doctor_name=(certifying_doctor_name or "").strip(),
                notes=(notes or "").strip(),
                corrects=corrects,
                correction_reason=(correction_reason or "").strip(),
                created_by=user,
            )
    except IntegrityError:
        raise SupportConflict("This death register entry was already corrected.") from None
    audit(request, user, facility, "mrd.death_register.recorded", "death_register", row.pk, number=row.register_number)
    return row


# ---------------------------------------------------------------- Feedback & Grievances

@transaction.atomic
def save_feedback_config(*, facility, praise_sla_hours=None, complaint_sla_hours=None, grievance_sla_hours=None, user, request=None) -> FeedbackConfig:
    hold_module(facility, "feedback")
    for label, val in (("praise", praise_sla_hours), ("complaint", complaint_sla_hours), ("grievance", grievance_sla_hours)):
        if val is not None and int(val) <= 0:
            raise SupportError(f"SLA target hours for {label} must be positive.")
    config, _ = FeedbackConfig.objects.update_or_create(
        facility=facility,
        defaults={
            "tenant_id": facility.tenant_id,
            "praise_sla_hours": praise_sla_hours,
            "complaint_sla_hours": complaint_sla_hours,
            "grievance_sla_hours": grievance_sla_hours,
            "created_by": user,
            "updated_by": user,
        },
    )
    audit(request, user, facility, "feedback.config.saved", "feedback_config", config.pk)
    return config


@transaction.atomic
def create_feedback_entry(*, facility, entry_type, category, summary, details="", patient_id=None, submitter_name="", sla_target_hours=None, user, request=None) -> FeedbackEntry:
    hold_module(facility, "feedback")
    if entry_type not in FeedbackEntry.EntryType.values:
        raise SupportError("Choose praise, complaint, or grievance.")
    patient = _facility_patient(facility, patient_id) if patient_id else None
    if sla_target_hours is None:
        cfg = FeedbackConfig.objects.filter(facility=facility).first()
        if cfg is not None:
            sla_target_hours = getattr(cfg, f"{entry_type}_sla_hours")
    if sla_target_hours is not None and int(sla_target_hours) <= 0:
        raise SupportError("SLA target hours must be positive.")
    now = timezone.now()
    sla_due_at = now + timedelta(hours=int(sla_target_hours)) if sla_target_hours else None
    entry = FeedbackEntry.objects.create(
        facility=facility,
        entry_number=next_doc_number(facility, "FBK"),
        entry_type=entry_type,
        category=required(category, "Enter feedback category."),
        patient=patient,
        submitter_name=(submitter_name or "").strip(),
        summary=required(summary, "Enter feedback summary."),
        details=(details or "").strip(),
        sla_target_hours=int(sla_target_hours) if sla_target_hours else None,
        sla_due_at=sla_due_at,
        status=FeedbackEntry.Status.OPEN,
        created_by=user,
    )
    audit(request, user, facility, "feedback.entry.created", "feedback_entry", entry.pk,
          number=entry.entry_number, entry_type=entry.entry_type)
    return entry


@transaction.atomic
def update_feedback_entry(*, facility, entry_id, status, response_note="", user, request=None) -> FeedbackEntry:
    hold_module(facility, "feedback")
    entry = FeedbackEntry.objects.select_for_update().filter(pk=entry_id, facility=facility).first()
    if entry is None:
        raise SupportError("Feedback entry not found.")
    if entry.status == FeedbackEntry.Status.RESOLVED:
        raise SupportConflict("Resolved feedback entries cannot be modified.")
    allowed = {
        FeedbackEntry.Status.OPEN: {FeedbackEntry.Status.IN_REVIEW, FeedbackEntry.Status.ESCALATED, FeedbackEntry.Status.RESOLVED},
        FeedbackEntry.Status.IN_REVIEW: {FeedbackEntry.Status.ESCALATED, FeedbackEntry.Status.RESOLVED},
        FeedbackEntry.Status.ESCALATED: {FeedbackEntry.Status.IN_REVIEW, FeedbackEntry.Status.RESOLVED},
    }
    if status not in allowed.get(entry.status, set()):
        raise SupportConflict(f"Cannot move feedback from {entry.status} to {status}.")
    now = timezone.now()
    if status == FeedbackEntry.Status.RESOLVED:
        entry.response_note = required(response_note, "Enter a response note before resolving.")
        entry.resolved_at = now
        entry.resolved_by = user
    elif response_note.strip():
        entry.response_note = response_note.strip()
    entry.status = status
    entry.updated_by = user
    entry.save()
    audit(request, user, facility, f"feedback.entry.{status}", "feedback_entry", entry.pk, number=entry.entry_number)
    return entry
