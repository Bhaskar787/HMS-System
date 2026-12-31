"""Read-only queries for support modules, module switch-off blockers, and patient merge blockers."""
from django.db.models import Q
from django.utils import timezone

from apps.ipd.models import Admission, BedStay
from apps.patients.selectors import authorized_patients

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


def module_blocker(facility, module_code: str) -> str:
    """Return a readable blocker message if the support module cannot be disabled."""
    if module_code == "cssd":
        running = SterilisationCycle.objects.filter(facility=facility, status=SterilisationCycle.Status.RUNNING).count()
        issued = TrayIssue.objects.filter(facility=facility, status=TrayIssue.Status.ISSUED).count()
        if running or issued:
            return f"CSSD cannot be disabled while {running} cycles are running and {issued} trays remain issued."
    elif module_code == "dietary":
        active = DietOrder.objects.filter(facility=facility, status=DietOrder.Status.ACTIVE).count()
        if active:
            return f"Dietary cannot be disabled while {active} active diet orders exist."
    elif module_code == "housekeeping":
        tasks = CleaningTask.objects.filter(facility=facility, status__in=CleaningTask.OPEN).count()
        batches = LaundryBatch.objects.filter(
            facility=facility, status__in=(LaundryBatch.Status.SENT, LaundryBatch.Status.WASHED)
        ).count()
        if tasks or batches:
            return f"Housekeeping cannot be disabled while {tasks} cleaning tasks and {batches} laundry batches are open."
    elif module_code == "ambulance":
        trips = AmbulanceTrip.objects.filter(facility=facility, status__in=AmbulanceTrip.ACTIVE).count()
        if trips:
            return f"Ambulance cannot be disabled while {trips} trips are active."
    elif module_code == "biomedical":
        tickets = BreakdownTicket.objects.filter(facility=facility, status__in=BreakdownTicket.OPEN).count()
        if tickets:
            return f"Biomedical cannot be disabled while {tickets} breakdown tickets remain open."
    elif module_code == "mrd":
        borrowed = RecordFolder.objects.filter(facility=facility, status=RecordFolder.Status.BORROWED).count()
        reviews = CodingReview.objects.filter(facility=facility, status=CodingReview.Status.PENDING).count()
        if borrowed or reviews:
            return f"MRD cannot be disabled while {borrowed} folders are borrowed and {reviews} coding reviews are pending."
    elif module_code == "feedback":
        open_entries = FeedbackEntry.objects.filter(facility=facility, status__in=FeedbackEntry.OPEN).count()
        if open_entries:
            return f"Feedback cannot be disabled while {open_entries} entries remain unresolved."
    return ""


def merge_rows(patient_ids) -> dict:
    """Support records a patient merge must inspect and lock without waiting."""
    def locked(qs, *fields):
        return list(qs.select_for_update(nowait=True, of=("self",)).order_by("pk").values("id", *fields))

    return {
        "support_open_ambulance_trips": locked(
            AmbulanceTrip.objects.filter(patient_id__in=patient_ids, status__in=AmbulanceTrip.ACTIVE), "status"
        ),
        "support_borrowed_mrd_folders": locked(
            RecordFolder.objects.filter(patient_id__in=patient_ids, status=RecordFolder.Status.BORROWED), "status"
        ),
        "support_pending_coding_reviews": locked(
            CodingReview.objects.filter(patient_id__in=patient_ids, status=CodingReview.Status.PENDING), "status"
        ),
        "support_active_diet_orders": locked(
            DietOrder.objects.filter(patient_id__in=patient_ids, status=DietOrder.Status.ACTIVE), "status"
        ),
        "support_open_tray_issues": locked(
            TrayIssue.objects.filter(patient_id__in=patient_ids, status=TrayIssue.Status.ISSUED), "status"
        ),
    }


def merge_blockers(rows) -> list[str]:
    blockers = []
    if rows["support_open_ambulance_trips"]:
        blockers.append("An active ambulance trip exists for the patient.")
    if rows["support_borrowed_mrd_folders"]:
        blockers.append("A borrowed MRD record folder must be returned first.")
    if rows["support_pending_coding_reviews"]:
        blockers.append("A pending MRD coding review exists.")
    if rows["support_active_diet_orders"]:
        blockers.append("An active inpatient diet order exists.")
    if rows["support_open_tray_issues"]:
        blockers.append("An issued CSSD instrument tray is linked to this patient.")
    return blockers


def visible_patient_rows(queryset, request, facility, *, allow_null=True):
    allowed = authorized_patients(request, facility).values("pk")
    cond = Q(patient__in=allowed)
    if allow_null:
        cond |= Q(patient__isnull=True)
    return queryset.filter(cond)


def kitchen_meal_list(request, facility, *, meal_date=None, meal_slot=None, ward_id=None):
    """Build the kitchen meal preparation & delivery list for active diet orders on open admissions."""
    target_date = meal_date or timezone.localdate()
    allowed_patients = authorized_patients(request, facility).values("pk")
    orders = (
        DietOrder.objects.filter(
            facility=facility,
            status=DietOrder.Status.ACTIVE,
            admission__status=Admission.Status.ADMITTED,
            patient__in=allowed_patients,
        )
        .select_related("patient", "diet_type", "admission__encounter")
        .order_by("patient__name_normalized", "pk")
    )
    order_list = list(orders)
    stays = {
        stay.admission_id: stay
        for stay in BedStay.objects.filter(
            facility=facility,
            admission_id__in=[o.admission_id for o in order_list],
            ended_at__isnull=True,
        ).select_related("bed__room__ward")
    }
    deliveries = {}
    if order_list:
        deliv_qs = MealDelivery.objects.filter(
            facility=facility,
            diet_order_id__in=[o.pk for o in order_list],
            meal_date=target_date,
        )
        if meal_slot:
            deliv_qs = deliv_qs.filter(meal_slot=meal_slot)
        for d in deliv_qs.select_related("delivered_by__staff_profile"):
            deliveries[(d.diet_order_id, d.meal_slot)] = d

    slots = [meal_slot] if meal_slot else list(MealDelivery.MealSlot.values)
    rows = []
    for order in order_list:
        stay = stays.get(order.admission_id)
        ward = stay.bed.room.ward if stay else None
        if ward_id and (ward is None or str(ward.pk) != str(ward_id)):
            continue
        for slot in slots:
            delivery = deliveries.get((order.pk, slot))
            rows.append({
                "diet_order_id": order.pk,
                "admission_id": order.admission_id,
                "admission_number": order.admission.encounter.number,
                "patient_id": order.patient_id,
                "patient_uhid": order.patient.uhid,
                "patient_name": order.patient.name,
                "ward_id": ward.pk if ward else None,
                "ward_name": ward.name if ward else "",
                "bed_code": stay.bed.code if stay else "",
                "diet_type_id": order.diet_type_id,
                "diet_type_code": order.diet_type.code,
                "diet_type_name": order.diet_type.name,
                "is_npo": order.diet_type.is_npo,
                "allergies_note": order.allergies_note,
                "meal_notes": order.meal_notes,
                "meal_date": target_date,
                "meal_slot": slot,
                "delivery_id": delivery.pk if delivery else None,
                "delivery_status": delivery.status if delivery else MealDelivery.Status.PENDING,
                "delivered_at": delivery.delivered_at if delivery else None,
                "delivery_notes": delivery.notes if delivery else "",
            })
    return rows


def feedback_config_for(facility):
    return FeedbackConfig.objects.filter(facility=facility).first()
