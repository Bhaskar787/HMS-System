from urllib.parse import quote

from apps.core.modules import is_module_enabled
from apps.patients.selectors import authorized_patients, visible_patient_queryset

from .models import ImagingOrder, PacsConfig


def visible_orders(request, facility):
    return (
        ImagingOrder.objects.filter(facility=facility, patient__in=authorized_patients(request, facility))
        .select_related(
            "patient",
            "procedure",
            "procedure__default_template",
            "modality",
            "department",
            "ordering_practitioner__staff",
            "report",
            "report__drafted_by",
            "report__authorised_by",
        )
        .prefetch_related("dose_logs", "pacs_links", "report__versions", "report__addenda")
    )


def modality_worklist(facility, *, modality_code: str = "", ae_title: str = ""):
    """DICOM Modality Worklist (MWL) items for scheduled/ordered studies of visible patients."""
    qs = (
        ImagingOrder.objects.filter(
            facility=facility,
            status__in=(ImagingOrder.Status.ORDERED, ImagingOrder.Status.SCHEDULED),
            patient__in=visible_patient_queryset(facility),
        )
        .select_related("patient", "procedure", "modality")
        .order_by("priority", "scheduled_at", "created_at")
    )
    if modality_code:
        qs = qs.filter(modality__code=modality_code)
    if ae_title:
        qs = qs.filter(modality__ae_title=ae_title)
    return [
        {
            "order_id": str(order.pk),
            "AccessionNumber": order.accession_number,
            "PatientID": order.patient.uhid,
            "PatientName": order.patient.name,
            "PatientSex": order.patient.sex,
            "PatientBirthDate": order.patient.dob.strftime("%Y%m%d") if order.patient.dob else "",
            "Modality": order.modality.modality_type,
            "ScheduledStationAETitle": order.modality.ae_title,
            "ScheduledProcedureStepStartDateTime": (
                order.scheduled_at.isoformat() if order.scheduled_at else order.created_at.isoformat()
            ),
            "ScheduledProcedureStepDescription": order.procedure.name,
            "RequestedProcedureID": order.procedure.code,
            "Priority": order.priority.upper(),
            "OrderStatus": order.status,
        }
        for order in qs
    ]


def build_pacs_viewer_url(facility, study_instance_uid: str, accession_number: str) -> str:
    if not is_module_enabled(facility, "pacs"):
        return ""
    cfg = PacsConfig.objects.filter(facility=facility, is_active=True).first()
    if not cfg or not cfg.viewer_url_template:
        return ""
    return (
        cfg.viewer_url_template
        .replace("{study_instance_uid}", quote(study_instance_uid, safe=""))
        .replace("{accession_number}", quote(accession_number, safe=""))
    )


def module_blocker(facility) -> str:
    count = ImagingOrder.objects.filter(facility=facility, status__in=ImagingOrder.OPEN_STATUSES).count()
    return (
        f"Radiology cannot be disabled while {count} imaging orders are open or awaiting authorisation."
        if count
        else ""
    )


def merge_rows(patient_ids) -> dict:
    orders = ImagingOrder.objects.filter(patient_id__in=patient_ids)
    return {
        "imaging_orders": list(
            orders.select_for_update(nowait=True, of=("self",)).order_by("pk").values("id", "status", "updated_at")
        ),
    }


def merge_blockers(rows) -> list[str]:
    if any(r["status"] in ImagingOrder.OPEN_STATUSES for r in rows.get("imaging_orders", [])):
        return ["Open or unreported imaging orders exist. Authorise or cancel them first."]
    return []
