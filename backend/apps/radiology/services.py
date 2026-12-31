from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from apps.charges.services import capture_charge, release_source
from apps.core.audit import record_security_event
from apps.core.models import Department
from apps.core.modules import is_module_enabled, require_module
from apps.core.services import next_number
from apps.emr.models import Encounter
from apps.identity.models import PractitionerProfile
from apps.ipd.models import Admission
from apps.patients.models import Patient

from .models import (
    DoseLog,
    ImagingAddendum,
    ImagingOrder,
    ImagingProcedure,
    ImagingReport,
    ImagingReportVersion,
    Modality,
    PacsConfig,
    PacsStudyLink,
    ReportTemplate,
)


class RadiologyError(Exception):
    pass


class RadiologyConflict(RadiologyError):
    pass


def _non_neg_decimal(value, label: str):
    if value is None or value == "":
        return None
    try:
        dec = Decimal(str(value))
    except InvalidOperation:
        raise RadiologyError(f"Enter a valid number for {label}.")
    if not dec.is_finite() or dec < 0:
        raise RadiologyError(f"{label} cannot be negative.")
    return dec


@transaction.atomic
def save_modality(*, facility, code: str, name: str, modality_type: str, ae_title: str = "",
                  room: str = "", department_id=None, is_active: bool = True, modality_id=None) -> Modality:
    department = None
    if department_id:
        department = Department.objects.filter(pk=department_id, facility=facility).first()
        if not department:
            raise RadiologyError("Department not found at this facility.")
    code = code.strip().upper()
    name = name.strip()
    if not code or not name:
        raise RadiologyError("Modality code and name are required.")
    if modality_id:
        row = Modality.objects.select_for_update().filter(pk=modality_id, facility=facility).first()
        if not row:
            raise RadiologyError("Modality not found.")
        row.code = code
        row.name = name
        row.modality_type = modality_type
        row.ae_title = ae_title.strip()
        row.room = room.strip()
        row.department = department
        row.is_active = is_active
        row.save()
        return row
    if Modality.objects.filter(facility=facility, code=code).exists():
        raise RadiologyConflict("A modality with this code already exists at this facility.")
    return Modality.objects.create(
        tenant=facility.tenant,
        facility=facility,
        code=code,
        name=name,
        modality_type=modality_type,
        ae_title=ae_title.strip(),
        room=room.strip(),
        department=department,
        is_active=is_active,
    )


@transaction.atomic
def save_procedure(*, facility, code: str, name: str, modality_id, requires_contrast: bool = False,
                   prep_notes: str = "", default_template_id=None, is_active: bool = True,
                   procedure_id=None) -> ImagingProcedure:
    modality = Modality.objects.filter(pk=modality_id, facility=facility).first()
    if not modality:
        raise RadiologyError("Choose a modality at this facility.")
    template = None
    if default_template_id:
        template = ReportTemplate.objects.filter(pk=default_template_id, facility=facility).first()
        if not template:
            raise RadiologyError("Report template not found at this facility.")
    code = code.strip().upper()
    name = name.strip()
    if not code or not name:
        raise RadiologyError("Procedure code and name are required.")
    if procedure_id:
        row = ImagingProcedure.objects.select_for_update().filter(pk=procedure_id, facility=facility).first()
        if not row:
            raise RadiologyError("Imaging procedure not found.")
        row.code = code
        row.name = name
        row.modality = modality
        row.requires_contrast = requires_contrast
        row.prep_notes = prep_notes.strip()
        row.default_template = template
        row.is_active = is_active
        row.save()
        return row
    if ImagingProcedure.objects.filter(facility=facility, code=code).exists():
        raise RadiologyConflict("A procedure with this code already exists at this facility.")
    return ImagingProcedure.objects.create(
        tenant=facility.tenant,
        facility=facility,
        code=code,
        name=name,
        modality=modality,
        requires_contrast=requires_contrast,
        prep_notes=prep_notes.strip(),
        default_template=template,
        is_active=is_active,
    )


@transaction.atomic
def save_template(*, facility, code: str, name: str, modality_type: str = "",
                  sections=None, body_template: str = "", is_active: bool = True) -> ReportTemplate:
    code = code.strip().upper()
    name = name.strip()
    if not code or not name:
        raise RadiologyError("Template code and name are required.")
    if ReportTemplate.objects.filter(facility=facility, code=code).exists():
        raise RadiologyConflict("A report template with this code already exists at this facility.")
    return ReportTemplate.objects.create(
        tenant=facility.tenant,
        facility=facility,
        code=code,
        name=name,
        modality_type=modality_type,
        sections=list(sections or []),
        body_template=body_template,
        is_active=is_active,
    )


@transaction.atomic
def place_imaging_order(*, facility, patient_id, procedure_id, actor, encounter_id=None, admission_id=None,
                        department_id=None, ordering_practitioner_id=None,
                        priority: str = ImagingOrder.Priority.ROUTINE, clinical_indication: str = "",
                        pregnancy_status: str = ImagingOrder.PregnancyStatus.UNKNOWN,
                        contrast_allergy_screen: str = ImagingOrder.ContrastScreen.NOT_REQUIRED,
                        contrast_notes: str = "", scheduled_at=None, request=None) -> ImagingOrder:
    patient = Patient.objects.filter(pk=patient_id, registered_facility=facility).exclude(
        status=Patient.Status.MERGED
    ).first()
    if not patient:
        raise RadiologyError("Patient not found at this facility.")
    procedure = ImagingProcedure.objects.select_related("modality").filter(
        pk=procedure_id, facility=facility, is_active=True
    ).first()
    if not procedure:
        raise RadiologyError("Choose an active imaging procedure.")
    if not procedure.modality.is_active:
        raise RadiologyError("The procedure's modality is currently inactive.")

    indication = clinical_indication.strip()
    if not indication:
        raise RadiologyError("Clinical indication is required.")
    if procedure.requires_contrast and contrast_allergy_screen == ImagingOrder.ContrastScreen.NOT_REQUIRED:
        raise RadiologyError("Contrast screening is required for contrast-enhanced procedures.")
    if contrast_allergy_screen == ImagingOrder.ContrastScreen.ALLERGY_FLAGGED and not contrast_notes.strip():
        raise RadiologyError("Provide contrast safety notes when an allergy or renal flag is raised.")

    encounter = None
    if encounter_id:
        encounter = Encounter.objects.filter(pk=encounter_id, facility=facility, patient=patient).first()
        if not encounter:
            raise RadiologyError("Encounter does not belong to this patient and facility.")
    admission = None
    if admission_id:
        admission = Admission.objects.filter(pk=admission_id, facility=facility, patient=patient).first()
        if not admission:
            raise RadiologyError("Admission does not belong to this patient and facility.")
    department = None
    if department_id:
        department = Department.objects.filter(pk=department_id, facility=facility).first()
        if not department:
            raise RadiologyError("Department not found at this facility.")
    elif encounter:
        department = encounter.department
    elif procedure.modality.department:
        department = procedure.modality.department

    practitioner = None
    if ordering_practitioner_id:
        practitioner = PractitionerProfile.objects.filter(
            pk=ordering_practitioner_id, staff__facility=facility
        ).first()
        if not practitioner:
            raise RadiologyError("Ordering practitioner not found at this facility.")
    elif actor and actor.is_authenticated:
        practitioner = PractitionerProfile.objects.filter(staff__user=actor, staff__facility=facility).first()

    year = timezone.localdate().year
    seq = next_number(scope=facility.code, series_type=f"RAD-{year}")
    accession = f"RAD-{year}-{seq:06d}"

    initial_status = ImagingOrder.Status.SCHEDULED if scheduled_at else ImagingOrder.Status.ORDERED
    order = ImagingOrder.objects.create(
        tenant=facility.tenant,
        facility=facility,
        accession_number=accession,
        patient=patient,
        encounter=encounter,
        admission=admission,
        department=department,
        ordering_practitioner=practitioner,
        procedure=procedure,
        modality=procedure.modality,
        priority=priority,
        clinical_indication=indication,
        pregnancy_status=pregnancy_status,
        contrast_allergy_screen=contrast_allergy_screen,
        contrast_notes=contrast_notes.strip(),
        status=initial_status,
        scheduled_at=scheduled_at,
    )
    capture_charge(
        facility=facility,
        patient=patient,
        source_module="radiology",
        source_type="imaging_order",
        source_id=order.pk,
        service_code=f"RAD-{procedure.code}",
        description=f"{procedure.name} ({order.accession_number})",
        unit_price=None,
    )
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="radiology.order.placed",
        result="success",
        resource_type="imaging_order",
        resource_id=order.pk,
        metadata={"accession_number": order.accession_number, "procedure_code": procedure.code},
    )
    return order


@transaction.atomic
def schedule_imaging_order(*, facility, order_id, scheduled_at, modality_id=None, actor=None, request=None) -> ImagingOrder:
    order = ImagingOrder.objects.select_for_update().filter(pk=order_id, facility=facility).first()
    if not order:
        raise RadiologyError("Imaging order not found.")
    if order.status not in (ImagingOrder.Status.ORDERED, ImagingOrder.Status.SCHEDULED):
        raise RadiologyConflict(f"Cannot schedule an order in status '{order.status}'.")
    if modality_id:
        modality = Modality.objects.filter(pk=modality_id, facility=facility, is_active=True).first()
        if not modality:
            raise RadiologyError("Choose an active modality at this facility.")
        order.modality = modality
    order.scheduled_at = scheduled_at
    order.status = ImagingOrder.Status.SCHEDULED
    order.revision += 1
    order.save(update_fields=["modality", "scheduled_at", "status", "revision", "updated_at"])
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="radiology.order.scheduled",
        result="success",
        resource_type="imaging_order",
        resource_id=order.pk,
        metadata={"accession_number": order.accession_number},
    )
    return order


@transaction.atomic
def cancel_imaging_order(*, facility, order_id, reason: str, actor, request=None) -> ImagingOrder:
    reason = (reason or "").strip()
    if not reason:
        raise RadiologyError("A cancellation reason is required.")
    order = ImagingOrder.objects.select_for_update().filter(pk=order_id, facility=facility).first()
    if not order:
        raise RadiologyError("Imaging order not found.")
    if order.status in (
        ImagingOrder.Status.COMPLETED,
        ImagingOrder.Status.REPORTED,
        ImagingOrder.Status.AUTHORISED,
        ImagingOrder.Status.CANCELLED,
    ):
        raise RadiologyConflict(f"Cannot cancel an imaging order that is already '{order.status}'.")
    order.status = ImagingOrder.Status.CANCELLED
    order.cancelled_at = timezone.now()
    order.cancelled_by = actor
    order.cancel_reason = reason[:300]
    order.revision += 1
    order.save(update_fields=["status", "cancelled_at", "cancelled_by", "cancel_reason", "revision", "updated_at"])
    release_source(
        facility=facility,
        source_module="radiology",
        source_type="imaging_order",
        source_id=order.pk,
        reason=reason,
        actor=actor,
        request=request,
    )
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="radiology.order.cancelled",
        result="success",
        resource_type="imaging_order",
        resource_id=order.pk,
        metadata={"accession_number": order.accession_number},
    )
    return order


@transaction.atomic
def update_mpps(*, facility, order_id, mpps_status: str, actor, study_instance_uid: str = "",
                dose_data=None, request=None) -> ImagingOrder:
    order = ImagingOrder.objects.select_for_update().select_related("modality").filter(
        pk=order_id, facility=facility
    ).first()
    if not order:
        raise RadiologyError("Imaging order not found.")
    now = timezone.now()
    code = (mpps_status or "").strip().upper()
    if code == "IN PROGRESS":
        if order.status not in (ImagingOrder.Status.ORDERED, ImagingOrder.Status.SCHEDULED):
            raise RadiologyConflict(f"Cannot start MPPS from status '{order.status}'.")
        order.status = ImagingOrder.Status.IN_PROGRESS
        order.started_at = now
        order.revision += 1
        order.save(update_fields=["status", "started_at", "revision", "updated_at"])
    elif code == "COMPLETED":
        if order.status not in (
            ImagingOrder.Status.ORDERED,
            ImagingOrder.Status.SCHEDULED,
            ImagingOrder.Status.IN_PROGRESS,
        ):
            raise RadiologyConflict(f"Cannot complete MPPS from status '{order.status}'.")
        if order.started_at is None:
            order.started_at = now
        order.status = ImagingOrder.Status.COMPLETED
        order.completed_at = now
        order.revision += 1
        order.save(update_fields=["status", "started_at", "completed_at", "revision", "updated_at"])
        if dose_data:
            log_dose(facility=facility, order_id=order.pk, actor=actor, **dose_data)
        if study_instance_uid.strip() and is_module_enabled(facility, "pacs"):
            PacsStudyLink.objects.get_or_create(
                facility=facility,
                order=order,
                study_instance_uid=study_instance_uid.strip(),
                defaults={"tenant": facility.tenant},
            )
    elif code == "DISCONTINUED":
        if order.status not in (
            ImagingOrder.Status.ORDERED,
            ImagingOrder.Status.SCHEDULED,
            ImagingOrder.Status.IN_PROGRESS,
        ):
            raise RadiologyConflict(f"Cannot discontinue MPPS from status '{order.status}'.")
        order.status = ImagingOrder.Status.SCHEDULED
        order.started_at = None
        order.revision += 1
        order.save(update_fields=["status", "started_at", "revision", "updated_at"])
    else:
        raise RadiologyError("Unsupported MPPS status. Use 'IN PROGRESS', 'COMPLETED', or 'DISCONTINUED'.")

    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="radiology.mpps.updated",
        result="success",
        resource_type="imaging_order",
        resource_id=order.pk,
        metadata={"accession_number": order.accession_number, "mpps_status": code},
    )
    return order


@transaction.atomic
def log_dose(*, facility, order_id, actor, kvp=None, mas=None, ctdi_vol=None, dlp=None, dap=None,
             notes: str = "", request=None) -> DoseLog:
    order = ImagingOrder.objects.select_for_update().select_related("modality").filter(
        pk=order_id, facility=facility
    ).first()
    if not order:
        raise RadiologyError("Imaging order not found.")
    if order.status == ImagingOrder.Status.CANCELLED:
        raise RadiologyConflict("Cannot log radiation dose for a cancelled order.")
    values = {
        "kvp": _non_neg_decimal(kvp, "kVp"),
        "mas": _non_neg_decimal(mas, "mAs"),
        "ctdi_vol": _non_neg_decimal(ctdi_vol, "CTDIvol"),
        "dlp": _non_neg_decimal(dlp, "DLP"),
        "dap": _non_neg_decimal(dap, "DAP"),
    }
    if all(v is None for v in values.values()):
        raise RadiologyError("Provide at least one radiation dose metric.")
    row = DoseLog.objects.create(
        tenant=facility.tenant,
        facility=facility,
        order=order,
        modality=order.modality,
        **values,
        notes=(notes or "").strip()[:300],
        recorded_by=actor,
        recorded_at=timezone.now(),
    )
    return row


@transaction.atomic
def save_report_draft(*, facility, order_id, findings: str, impression: str, actor,
                      template_id=None, structured_data=None, is_critical_finding: bool = False,
                      critical_communicated_to: str = "", request=None) -> ImagingReport:
    order = ImagingOrder.objects.select_for_update().filter(pk=order_id, facility=facility).first()
    if not order:
        raise RadiologyError("Imaging order not found.")
    if order.status in (ImagingOrder.Status.ORDERED, ImagingOrder.Status.SCHEDULED, ImagingOrder.Status.IN_PROGRESS):
        raise RadiologyConflict("Complete image acquisition before drafting a report.")
    if order.status == ImagingOrder.Status.CANCELLED:
        raise RadiologyConflict("Cannot report a cancelled order.")
    findings_text = (findings or "").strip()
    impression_text = (impression or "").strip()
    if not findings_text or not impression_text:
        raise RadiologyError("Both findings and impression are required.")
    template = None
    if template_id:
        template = ReportTemplate.objects.filter(pk=template_id, facility=facility).first()
        if not template:
            raise RadiologyError("Report template not found at this facility.")

    report = ImagingReport.objects.select_for_update().filter(order=order).first()
    if report is None:
        report = ImagingReport.objects.create(
            tenant=facility.tenant,
            facility=facility,
            order=order,
            status=ImagingReport.Status.DRAFT,
            current_version=1,
            drafted_by=actor,
        )
        version_no = 1
    else:
        if report.status == ImagingReport.Status.AUTHORISED:
            raise RadiologyConflict("An authorised report is locked; append an addendum instead.")
        version_no = report.current_version + 1
        report.current_version = version_no
        report.drafted_by = actor
        report.save(update_fields=["current_version", "drafted_by", "updated_at"])

    ImagingReportVersion.objects.create(
        tenant=facility.tenant,
        facility=facility,
        report=report,
        version_number=version_no,
        template=template,
        findings=findings_text,
        impression=impression_text,
        structured_data=structured_data or {},
        is_critical_finding=bool(is_critical_finding),
        critical_communicated_to=(critical_communicated_to or "").strip()[:200],
    )
    order.status = ImagingOrder.Status.REPORTED
    order.revision += 1
    order.save(update_fields=["status", "revision", "updated_at"])
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="radiology.report.draft_saved",
        result="success",
        resource_type="imaging_report",
        resource_id=report.pk,
        metadata={"accession_number": order.accession_number, "version": version_no},
    )
    return report


@transaction.atomic
def authorise_report(*, facility, order_id, actor, request=None) -> ImagingReport:
    order = ImagingOrder.objects.select_for_update().filter(pk=order_id, facility=facility).first()
    if not order:
        raise RadiologyError("Imaging order not found.")
    report = ImagingReport.objects.select_for_update().filter(order=order).first()
    if not report:
        raise RadiologyError("Save a draft report before authorising.")
    if report.status == ImagingReport.Status.AUTHORISED:
        raise RadiologyConflict("This report is already authorised.")
    if not report.versions.exists():
        raise RadiologyError("Report has no saved version to authorise.")
    now = timezone.now()
    report.status = ImagingReport.Status.AUTHORISED
    report.authorised_by = actor
    report.authorised_at = now
    report.save(update_fields=["status", "authorised_by", "authorised_at", "updated_at"])

    order.status = ImagingOrder.Status.AUTHORISED
    order.revision += 1
    order.save(update_fields=["status", "revision", "updated_at"])
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="radiology.report.authorised",
        result="success",
        resource_type="imaging_report",
        resource_id=report.pk,
        metadata={"accession_number": order.accession_number, "version": report.current_version},
    )
    return report


@transaction.atomic
def add_report_addendum(*, facility, order_id, reason: str, text: str, actor, request=None) -> ImagingAddendum:
    order = ImagingOrder.objects.select_for_update().filter(pk=order_id, facility=facility).first()
    if not order:
        raise RadiologyError("Imaging order not found.")
    report = ImagingReport.objects.select_for_update().filter(order=order).first()
    if not report or report.status != ImagingReport.Status.AUTHORISED:
        raise RadiologyConflict("Addenda can only be appended to an authorised report.")
    reason_clean = (reason or "").strip()
    text_clean = (text or "").strip()
    if not reason_clean or not text_clean:
        raise RadiologyError("Both addendum reason and text are required.")
    last_no = report.addenda.order_by("-addendum_number").values_list("addendum_number", flat=True).first() or 0
    row = ImagingAddendum.objects.create(
        tenant=facility.tenant,
        facility=facility,
        report=report,
        addendum_number=last_no + 1,
        reason=reason_clean[:300],
        text=text_clean,
        signed_by=actor,
        signed_at=timezone.now(),
    )
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="radiology.report.addendum_added",
        result="success",
        resource_type="imaging_report",
        resource_id=report.pk,
        metadata={"accession_number": order.accession_number, "addendum_number": row.addendum_number},
    )
    return row


@transaction.atomic
def save_pacs_config(*, facility, viewer_url_template: str = "", ae_title: str = "",
                     dicomweb_base_url: str = "", is_active: bool = True) -> PacsConfig:
    require_module(facility, "pacs")
    cfg = PacsConfig.objects.select_for_update().filter(facility=facility).first()
    if cfg is None:
        return PacsConfig.objects.create(
            tenant=facility.tenant,
            facility=facility,
            viewer_url_template=viewer_url_template.strip(),
            ae_title=ae_title.strip(),
            dicomweb_base_url=dicomweb_base_url.strip(),
            is_active=is_active,
        )
    cfg.viewer_url_template = viewer_url_template.strip()
    cfg.ae_title = ae_title.strip()
    cfg.dicomweb_base_url = dicomweb_base_url.strip()
    cfg.is_active = is_active
    cfg.save()
    return cfg


@transaction.atomic
def link_pacs_study(*, facility, order_id, study_instance_uid: str, series_count: int = 0,
                    instance_count: int = 0, notes: str = "", actor=None, request=None) -> PacsStudyLink:
    require_module(facility, "pacs")
    order = ImagingOrder.objects.filter(pk=order_id, facility=facility).first()
    if not order:
        raise RadiologyError("Imaging order not found.")
    uid = (study_instance_uid or "").strip()
    if not uid:
        raise RadiologyError("StudyInstanceUID is required.")
    if PacsStudyLink.objects.filter(facility=facility, order=order, study_instance_uid=uid).exists():
        raise RadiologyConflict("This StudyInstanceUID is already linked to the order.")
    link = PacsStudyLink.objects.create(
        tenant=facility.tenant,
        facility=facility,
        order=order,
        study_instance_uid=uid,
        series_count=max(0, int(series_count or 0)),
        instance_count=max(0, int(instance_count or 0)),
        notes=(notes or "").strip()[:300],
    )
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="pacs.study.linked",
        result="success",
        resource_type="imaging_order",
        resource_id=order.pk,
        metadata={"accession_number": order.accession_number},
    )
    return link
