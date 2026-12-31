from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from apps.charges.services import capture_charge
from apps.core.audit import record_security_event
from apps.core.models import Department
from apps.core.services import next_number
from apps.emr.models import Encounter
from apps.ipd.models import Admission
from apps.patients.models import Patient

from .models import (
    BloodBankSettings,
    BloodComponent,
    BloodDonation,
    BloodDonor,
    BloodIssue,
    BloodRequest,
    CrossMatch,
    DonorScreening,
    TransfusionReaction,
    TransfusionRecord,
)


class BloodBankError(Exception):
    pass


class BloodBankConflict(BloodBankError):
    pass


def _pos_decimal(value, label: str) -> Decimal:
    try:
        dec = Decimal(str(value))
    except InvalidOperation:
        raise BloodBankError(f"Enter a valid number for {label}.")
    if not dec.is_finite() or dec <= 0:
        raise BloodBankError(f"{label} must be positive.")
    return dec


@transaction.atomic
def save_settings(*, facility, min_haemoglobin_g_dl=None, min_weight_kg=None,
                  min_donation_interval_days=None, crossmatch_validity_hours=None) -> BloodBankSettings:
    cfg = BloodBankSettings.objects.select_for_update().filter(facility=facility).first()
    if cfg is None:
        cfg = BloodBankSettings(tenant=facility.tenant, facility=facility)
    cfg.min_haemoglobin_g_dl = min_haemoglobin_g_dl
    cfg.min_weight_kg = min_weight_kg
    cfg.min_donation_interval_days = min_donation_interval_days
    cfg.crossmatch_validity_hours = crossmatch_validity_hours
    cfg.save()
    return cfg


@transaction.atomic
def register_donor(*, facility, full_name: str, phone: str, abo_group: str, rh_factor: str,
                   date_of_birth=None, age_years=None) -> BloodDonor:
    name = (full_name or "").strip()
    phone_clean = (phone or "").strip()
    if not name or not phone_clean:
        raise BloodBankError("Donor full name and phone are required.")
    seq = next_number(scope=facility.code, series_type="DON")
    donor_code = f"DON-{seq:06d}"
    return BloodDonor.objects.create(
        tenant=facility.tenant,
        facility=facility,
        donor_code=donor_code,
        full_name=name,
        phone=phone_clean,
        abo_group=abo_group,
        rh_factor=rh_factor,
        date_of_birth=date_of_birth,
        age_years=age_years,
    )


@transaction.atomic
def record_donor_screening(*, facility, donor_id, haemoglobin_g_dl, bp_systolic: int, bp_diastolic: int,
                           weight_kg, questionnaire_passed: bool, passed: bool, actor,
                           deferred_reason: str = "", defer_until=None, permanent_deferral: bool = False,
                           request=None) -> DonorScreening:
    donor = BloodDonor.objects.select_for_update().filter(pk=donor_id, facility=facility).first()
    if not donor:
        raise BloodBankError("Blood donor not found.")
    if donor.deferral_status == BloodDonor.DeferralStatus.PERMANENT:
        raise BloodBankConflict("Permanently deferred donors cannot be cleared for donation.")

    hb = _pos_decimal(haemoglobin_g_dl, "Haemoglobin")
    wt = _pos_decimal(weight_kg, "Weight")
    if bp_systolic <= 0 or bp_diastolic <= 0:
        raise BloodBankError("Blood pressure readings must be positive.")

    cfg = BloodBankSettings.objects.filter(facility=facility).first()
    if passed:
        if not questionnaire_passed:
            raise BloodBankError("Donor cannot pass screening when questionnaire failed.")
        if cfg:
            if cfg.min_haemoglobin_g_dl is not None and hb < cfg.min_haemoglobin_g_dl:
                raise BloodBankError(f"Haemoglobin is below facility minimum ({cfg.min_haemoglobin_g_dl} g/dL).")
            if cfg.min_weight_kg is not None and wt < cfg.min_weight_kg:
                raise BloodBankError(f"Weight is below facility minimum ({cfg.min_weight_kg} kg).")
            if cfg.min_donation_interval_days is not None and donor.last_donation_date:
                days_since = (timezone.localdate() - donor.last_donation_date).days
                if days_since < cfg.min_donation_interval_days:
                    raise BloodBankError(
                        f"Minimum donation interval ({cfg.min_donation_interval_days} days) has not elapsed."
                    )

    reason_clean = (deferred_reason or "").strip()
    if not passed and not reason_clean:
        raise BloodBankError("Provide a deferral reason when screening fails.")

    screening = DonorScreening.objects.create(
        tenant=facility.tenant,
        facility=facility,
        donor=donor,
        screened_at=timezone.now(),
        haemoglobin_g_dl=hb,
        bp_systolic=bp_systolic,
        bp_diastolic=bp_diastolic,
        weight_kg=wt,
        questionnaire_passed=questionnaire_passed,
        passed=passed,
        deferred_reason=reason_clean[:300],
        defer_until=defer_until if not passed else None,
        screened_by=actor,
    )

    if passed:
        donor.deferral_status = BloodDonor.DeferralStatus.ELIGIBLE
        donor.deferred_until = None
        donor.deferral_reason = ""
    else:
        donor.deferral_status = (
            BloodDonor.DeferralStatus.PERMANENT if permanent_deferral else BloodDonor.DeferralStatus.TEMPORARY
        )
        donor.deferred_until = None if permanent_deferral else defer_until
        donor.deferral_reason = reason_clean[:300]
    donor.save(update_fields=["deferral_status", "deferred_until", "deferral_reason", "updated_at"])

    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="blood_bank.donor.screened",
        result="success",
        resource_type="blood_donor",
        resource_id=donor.pk,
        metadata={"passed": passed},
    )
    return screening


@transaction.atomic
def collect_donation(*, facility, donor_id, screening_id, volume_ml: int, actor,
                     collection_date=None, components=None, request=None) -> BloodDonation:
    donor = BloodDonor.objects.select_for_update().filter(pk=donor_id, facility=facility).first()
    if not donor:
        raise BloodBankError("Blood donor not found.")
    today = timezone.localdate()
    if donor.deferral_status == BloodDonor.DeferralStatus.PERMANENT:
        raise BloodBankConflict("Donor is permanently deferred.")
    if donor.deferral_status == BloodDonor.DeferralStatus.TEMPORARY:
        if donor.deferred_until is None or donor.deferred_until >= today:
            raise BloodBankConflict("Donor is currently deferred.")

    screening = DonorScreening.objects.filter(pk=screening_id, facility=facility, donor=donor).first()
    if not screening or not screening.passed:
        raise BloodBankError("A passed donor screening record is required before collection.")
    if BloodDonation.objects.filter(screening=screening).exists():
        raise BloodBankConflict("This screening record has already been used for a donation.")
    if volume_ml <= 0:
        raise BloodBankError("Collection volume must be positive.")

    when = collection_date or timezone.now()
    year = when.date().year
    seq = next_number(scope=facility.code, series_type=f"BBU-{year}")
    unit_number = f"BBU-{year}-{seq:06d}"

    donation = BloodDonation.objects.create(
        tenant=facility.tenant,
        facility=facility,
        unit_number=unit_number,
        donor=donor,
        screening=screening,
        collection_date=when,
        volume_ml=volume_ml,
        abo_group=donor.abo_group,
        rh_factor=donor.rh_factor,
        collected_by=actor,
    )
    donor.last_donation_date = when.date()
    donor.save(update_fields=["last_donation_date", "updated_at"])

    for item in components or []:
        _create_component_row(
            facility=facility,
            donation=donation,
            component_type=item["component_type"],
            volume_ml=item["volume_ml"],
            expires_at=item["expires_at"],
            status=BloodComponent.Status.QUARANTINED,
        )

    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="blood_bank.donation.collected",
        result="success",
        resource_type="blood_donation",
        resource_id=donation.pk,
        metadata={"unit_number": donation.unit_number},
    )
    return donation


def _create_component_row(*, facility, donation: BloodDonation, component_type: str, volume_ml: int,
                          expires_at, status: str) -> BloodComponent:
    if volume_ml <= 0:
        raise BloodBankError("Component volume must be positive.")
    if expires_at <= donation.collection_date:
        raise BloodBankError("Component expiry must be after collection date.")
    existing_count = donation.components.filter(component_type=component_type).count()
    suffix = component_type.upper() if existing_count == 0 else f"{component_type.upper()}-{existing_count + 1}"
    component_code = f"{donation.unit_number}-{suffix}"
    return BloodComponent.objects.create(
        tenant=facility.tenant,
        facility=facility,
        donation=donation,
        component_code=component_code,
        component_type=component_type,
        abo_group=donation.abo_group,
        rh_factor=donation.rh_factor,
        volume_ml=volume_ml,
        expires_at=expires_at,
        status=status,
    )


@transaction.atomic
def record_tti_screening(*, facility, donation_id, hiv_status: str, hbv_status: str, hcv_status: str,
                         syphilis_status: str, malaria_status: str, actor, release_on_clear: bool = True,
                         request=None) -> BloodDonation:
    donation = BloodDonation.objects.select_for_update().filter(pk=donation_id, facility=facility).first()
    if not donation:
        raise BloodBankError("Blood donation not found.")

    markers = [hiv_status, hbv_status, hcv_status, syphilis_status, malaria_status]
    donation.hiv_status = hiv_status
    donation.hbv_status = hbv_status
    donation.hcv_status = hcv_status
    donation.syphilis_status = syphilis_status
    donation.malaria_status = malaria_status
    donation.tti_screened_at = timezone.now()
    donation.tti_screened_by = actor

    if any(m == BloodDonation.MarkerResult.REACTIVE for m in markers):
        donation.tti_status = BloodDonation.TtiStatus.REACTIVE
        donation.save()
        # Automatically quarantine all non-discarded components from a reactive donation
        for comp in donation.components.select_for_update().exclude(status=BloodComponent.Status.DISCARDED):
            if comp.status != BloodComponent.Status.QUARANTINED:
                comp.status = BloodComponent.Status.QUARANTINED
                comp.save(update_fields=["status", "updated_at"])
        record_security_event(
            request=request,
            actor=actor,
            facility=facility,
            action="blood_bank.tti.reactive_quarantined",
            result="success",
            resource_type="blood_donation",
            resource_id=donation.pk,
            metadata={"unit_number": donation.unit_number},
        )
        return donation

    if all(m == BloodDonation.MarkerResult.NEGATIVE for m in markers):
        donation.tti_status = BloodDonation.TtiStatus.CLEARED
        donation.save()
        if release_on_clear:
            now = timezone.now()
            for comp in donation.components.select_for_update().filter(
                status=BloodComponent.Status.QUARANTINED, expires_at__gt=now
            ):
                comp.status = BloodComponent.Status.AVAILABLE
                comp.save(update_fields=["status", "updated_at"])
    else:
        donation.tti_status = BloodDonation.TtiStatus.PENDING
        donation.save()

    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="blood_bank.tti.recorded",
        result="success",
        resource_type="blood_donation",
        resource_id=donation.pk,
        metadata={"unit_number": donation.unit_number, "tti_status": donation.tti_status},
    )
    return donation


@transaction.atomic
def register_component(*, facility, donation_id, component_type: str, volume_ml: int, expires_at) -> BloodComponent:
    donation = BloodDonation.objects.select_for_update().filter(pk=donation_id, facility=facility).first()
    if not donation:
        raise BloodBankError("Blood donation not found.")
    if donation.tti_status == BloodDonation.TtiStatus.REACTIVE:
        raise BloodBankConflict("Reactive donations are quarantined; components cannot be separated for inventory.")
    initial_status = (
        BloodComponent.Status.AVAILABLE
        if donation.tti_status == BloodDonation.TtiStatus.CLEARED
        else BloodComponent.Status.QUARANTINED
    )
    return _create_component_row(
        facility=facility,
        donation=donation,
        component_type=component_type,
        volume_ml=volume_ml,
        expires_at=expires_at,
        status=initial_status,
    )


@transaction.atomic
def release_component(*, facility, component_id, actor, request=None) -> BloodComponent:
    comp = BloodComponent.objects.select_for_update().select_related("donation").filter(
        pk=component_id, facility=facility
    ).first()
    if not comp:
        raise BloodBankError("Blood component not found.")
    if comp.donation.tti_status != BloodDonation.TtiStatus.CLEARED:
        raise BloodBankConflict("Only TTI-cleared units can be released from quarantine.")
    if comp.status != BloodComponent.Status.QUARANTINED:
        raise BloodBankConflict(f"Component is '{comp.status}', not quarantined.")
    if comp.expires_at <= timezone.now():
        raise BloodBankConflict("Expired component cannot be released to available inventory.")
    comp.status = BloodComponent.Status.AVAILABLE
    comp.save(update_fields=["status", "updated_at"])
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="blood_bank.component.released",
        result="success",
        resource_type="blood_component",
        resource_id=comp.pk,
        metadata={"component_code": comp.component_code},
    )
    return comp


@transaction.atomic
def discard_component(*, facility, component_id, reason: str, actor, request=None) -> BloodComponent:
    reason_clean = (reason or "").strip()
    if not reason_clean:
        raise BloodBankError("A discard reason is required.")
    comp = BloodComponent.objects.select_for_update().filter(pk=component_id, facility=facility).first()
    if not comp:
        raise BloodBankError("Blood component not found.")
    if comp.status in (BloodComponent.Status.TRANSFUSED, BloodComponent.Status.DISCARDED):
        raise BloodBankConflict(f"Cannot discard a component in status '{comp.status}'.")
    CrossMatch.objects.filter(component=comp, is_active=True).update(is_active=False)
    comp.status = BloodComponent.Status.DISCARDED
    comp.discard_reason = reason_clean[:300]
    comp.discarded_at = timezone.now()
    comp.discarded_by = actor
    comp.save(update_fields=["status", "discard_reason", "discarded_at", "discarded_by", "updated_at"])
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="blood_bank.component.discarded",
        result="success",
        resource_type="blood_component",
        resource_id=comp.pk,
        metadata={"component_code": comp.component_code},
    )
    return comp


@transaction.atomic
def create_blood_request(*, facility, patient_id, component_type: str, units_requested: int,
                         patient_abo: str, patient_rh: str, actor, urgency: str = BloodRequest.Urgency.ROUTINE,
                         indication: str = "", encounter_id=None, admission_id=None, department_id=None,
                         request=None) -> BloodRequest:
    patient = Patient.objects.filter(pk=patient_id, registered_facility=facility).exclude(
        status=Patient.Status.MERGED
    ).first()
    if not patient:
        raise BloodBankError("Patient not found at this facility.")
    if units_requested <= 0:
        raise BloodBankError("Requested units must be at least 1.")
    encounter = None
    if encounter_id:
        encounter = Encounter.objects.filter(pk=encounter_id, facility=facility, patient=patient).first()
        if not encounter:
            raise BloodBankError("Encounter does not belong to this patient and facility.")
    admission = None
    if admission_id:
        admission = Admission.objects.filter(pk=admission_id, facility=facility, patient=patient).first()
        if not admission:
            raise BloodBankError("Admission does not belong to this patient and facility.")
    department = None
    if department_id:
        department = Department.objects.filter(pk=department_id, facility=facility).first()
        if not department:
            raise BloodBankError("Department not found at this facility.")
    elif encounter:
        department = encounter.department

    year = timezone.localdate().year
    seq = next_number(scope=facility.code, series_type=f"BBR-{year}")
    req_no = f"BBR-{year}-{seq:06d}"

    row = BloodRequest.objects.create(
        tenant=facility.tenant,
        facility=facility,
        request_number=req_no,
        patient=patient,
        encounter=encounter,
        admission=admission,
        department=department,
        requested_by=actor,
        component_type=component_type,
        units_requested=units_requested,
        urgency=urgency,
        patient_abo=patient_abo,
        patient_rh=patient_rh,
        indication=(indication or "").strip(),
    )
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="blood_bank.request.created",
        result="success",
        resource_type="blood_request",
        resource_id=row.pk,
        metadata={"request_number": row.request_number},
    )
    return row


@transaction.atomic
def cancel_blood_request(*, facility, request_id, reason: str, actor, request=None) -> BloodRequest:
    reason_clean = (reason or "").strip()
    if not reason_clean:
        raise BloodBankError("A cancellation reason is required.")
    req = BloodRequest.objects.select_for_update().filter(pk=request_id, facility=facility).first()
    if not req:
        raise BloodBankError("Blood request not found.")
    if req.status in (BloodRequest.Status.ISSUED, BloodRequest.Status.CANCELLED):
        raise BloodBankConflict(f"Cannot cancel a request in status '{req.status}'.")
    # Release any active reservations held for this request
    active_matches = list(CrossMatch.objects.select_for_update().filter(blood_request=req, is_active=True))
    for match in active_matches:
        comp = BloodComponent.objects.select_for_update().get(pk=match.component_id)
        match.is_active = False
        match.save(update_fields=["is_active", "updated_at"])
        if comp.status == BloodComponent.Status.RESERVED:
            comp.status = BloodComponent.Status.AVAILABLE
            comp.save(update_fields=["status", "updated_at"])
    req.status = BloodRequest.Status.CANCELLED
    req.cancel_reason = reason_clean[:300]
    req.save(update_fields=["status", "cancel_reason", "updated_at"])
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="blood_bank.request.cancelled",
        result="success",
        resource_type="blood_request",
        resource_id=req.pk,
        metadata={"request_number": req.request_number},
    )
    return req


@transaction.atomic
def perform_crossmatch(*, facility, request_id, component_id, major_compatible: bool,
                       minor_compatible: bool, actor, expires_at=None, request=None) -> CrossMatch:
    req = BloodRequest.objects.select_for_update().filter(pk=request_id, facility=facility).first()
    if not req:
        raise BloodBankError("Blood request not found.")
    if req.status not in BloodRequest.OPEN_STATUSES:
        raise BloodBankConflict(f"Cannot crossmatch a request in status '{req.status}'.")

    comp = BloodComponent.objects.select_for_update().select_related("donation").filter(
        pk=component_id, facility=facility
    ).first()
    if not comp:
        raise BloodBankError("Blood component not found.")
    if comp.donation.tti_status != BloodDonation.TtiStatus.CLEARED:
        raise BloodBankConflict("Only TTI-cleared units can be crossmatched.")
    if comp.status != BloodComponent.Status.AVAILABLE:
        raise BloodBankConflict(f"Component '{comp.component_code}' is not available (status: {comp.status}).")
    if comp.component_type != req.component_type:
        raise BloodBankError("Component type does not match the blood request.")
    now = timezone.now()
    if comp.expires_at <= now:
        raise BloodBankConflict("Expired blood component cannot be crossmatched.")

    if expires_at is None:
        cfg = BloodBankSettings.objects.filter(facility=facility).first()
        if not cfg or not cfg.crossmatch_validity_hours:
            raise BloodBankError("Specify crossmatch expiry or configure crossmatch validity hours in Blood Bank settings.")
        expires_at = now + timedelta(hours=cfg.crossmatch_validity_hours)
    elif expires_at <= now:
        raise BloodBankError("Crossmatch expiry must be in the future.")

    compatible = bool(major_compatible and minor_compatible)
    result = CrossMatch.Compatibility.COMPATIBLE if compatible else CrossMatch.Compatibility.INCOMPATIBLE

    match = CrossMatch.objects.create(
        tenant=facility.tenant,
        facility=facility,
        blood_request=req,
        component=comp,
        major_compatible=major_compatible,
        minor_compatible=minor_compatible,
        compatibility_result=result,
        tested_by=actor,
        tested_at=now,
        expires_at=expires_at,
        is_active=compatible,
    )
    if compatible:
        comp.status = BloodComponent.Status.RESERVED
        comp.save(update_fields=["status", "updated_at"])
        if req.status == BloodRequest.Status.PENDING:
            req.status = BloodRequest.Status.CROSSMATCHED
            req.save(update_fields=["status", "updated_at"])

    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="blood_bank.crossmatch.recorded",
        result="success",
        resource_type="crossmatch",
        resource_id=match.pk,
        metadata={"component_code": comp.component_code, "compatible": compatible},
    )
    return match


@transaction.atomic
def release_crossmatch(*, facility, crossmatch_id, actor, request=None) -> CrossMatch:
    match = CrossMatch.objects.select_for_update().filter(pk=crossmatch_id, facility=facility).first()
    if not match:
        raise BloodBankError("Crossmatch record not found.")
    if not match.is_active:
        raise BloodBankConflict("Crossmatch reservation is already inactive.")
    comp = BloodComponent.objects.select_for_update().get(pk=match.component_id)
    match.is_active = False
    match.save(update_fields=["is_active", "updated_at"])
    if comp.status == BloodComponent.Status.RESERVED:
        comp.status = BloodComponent.Status.AVAILABLE
        comp.save(update_fields=["status", "updated_at"])
    return match


@transaction.atomic
def issue_blood_unit(*, facility, request_id, crossmatch_id, issued_to: str, actor, request=None) -> BloodIssue:
    recipient = (issued_to or "").strip()
    if not recipient:
        raise BloodBankError("Specify the ward, OT, or staff receiving the issued unit.")

    req = BloodRequest.objects.select_for_update().select_related("patient").filter(
        pk=request_id, facility=facility
    ).first()
    if not req:
        raise BloodBankError("Blood request not found.")
    if req.status not in BloodRequest.OPEN_STATUSES or req.units_issued >= req.units_requested:
        raise BloodBankConflict("This blood request has already been fulfilled or cancelled.")

    match = CrossMatch.objects.select_for_update().filter(
        pk=crossmatch_id, facility=facility, blood_request=req
    ).first()
    if not match:
        raise BloodBankError("Crossmatch record not found for this blood request.")
    if not match.is_active or match.compatibility_result != CrossMatch.Compatibility.COMPATIBLE:
        raise BloodBankConflict("An active compatible crossmatch is required before issuing.")
    now = timezone.now()
    if match.expires_at <= now:
        raise BloodBankConflict("Crossmatch has expired; repeat compatibility testing before issuing.")

    comp = BloodComponent.objects.select_for_update().select_related("donation").get(pk=match.component_id)
    if comp.donation.tti_status != BloodDonation.TtiStatus.CLEARED:
        raise BloodBankConflict("Reactive or unscreened blood units can never be issued.")
    if comp.status != BloodComponent.Status.RESERVED:
        raise BloodBankConflict(f"Component is in status '{comp.status}' and cannot be issued.")
    if comp.expires_at <= now:
        raise BloodBankConflict("Expired blood component cannot be issued.")

    match.is_active = False
    match.save(update_fields=["is_active", "updated_at"])

    comp.status = BloodComponent.Status.ISSUED
    comp.save(update_fields=["status", "updated_at"])

    req.units_issued += 1
    req.status = (
        BloodRequest.Status.ISSUED if req.units_issued >= req.units_requested else BloodRequest.Status.PARTIALLY_ISSUED
    )
    req.save(update_fields=["units_issued", "status", "updated_at"])

    year = now.date().year
    seq = next_number(scope=facility.code, series_type=f"BBI-{year}")
    issue_number = f"BBI-{year}-{seq:06d}"

    issue = BloodIssue.objects.create(
        tenant=facility.tenant,
        facility=facility,
        issue_number=issue_number,
        blood_request=req,
        component=comp,
        crossmatch=match,
        issued_by=actor,
        issued_to=recipient[:200],
        issued_at=now,
    )
    capture_charge(
        facility=facility,
        patient=req.patient,
        source_module="blood_bank",
        source_type="blood_issue",
        source_id=issue.pk,
        service_code=f"BB-{comp.component_type}",
        description=f"Blood component {comp.component_code} ({issue.issue_number})",
        unit_price=None,
        occurred_at=now,
    )
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="blood_bank.unit.issued",
        result="success",
        resource_type="blood_issue",
        resource_id=issue.pk,
        metadata={"issue_number": issue.issue_number, "component_code": comp.component_code},
    )
    return issue


@transaction.atomic
def start_transfusion(*, facility, issue_id, pre_vitals=None, actor, started_at=None, request=None) -> TransfusionRecord:
    issue = BloodIssue.objects.select_for_update().select_related("component").filter(
        pk=issue_id, facility=facility
    ).first()
    if not issue:
        raise BloodBankError("Blood issue not found.")
    if hasattr(issue, "transfusion"):
        raise BloodBankConflict("Transfusion has already been started for this issue.")
    row = TransfusionRecord.objects.create(
        tenant=facility.tenant,
        facility=facility,
        issue=issue,
        started_at=started_at or timezone.now(),
        pre_vitals=pre_vitals or {},
        recorded_by=actor,
    )
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="blood_bank.transfusion.started",
        result="success",
        resource_type="transfusion_record",
        resource_id=row.pk,
        metadata={"issue_number": issue.issue_number},
    )
    return row


@transaction.atomic
def complete_transfusion(*, facility, transfusion_id, actor, during_vitals=None, post_vitals=None,
                         stopped_due_to_reaction: bool = False, ended_at=None, request=None) -> TransfusionRecord:
    row = TransfusionRecord.objects.select_for_update().select_related("issue__component").filter(
        pk=transfusion_id, facility=facility
    ).first()
    if not row:
        raise BloodBankError("Transfusion record not found.")
    if row.status != TransfusionRecord.Status.IN_PROGRESS:
        raise BloodBankConflict("Transfusion is already closed.")
    row.ended_at = ended_at or timezone.now()
    if during_vitals is not None:
        row.during_vitals = during_vitals
    if post_vitals is not None:
        row.post_vitals = post_vitals
    row.status = (
        TransfusionRecord.Status.STOPPED_REACTION
        if stopped_due_to_reaction
        else TransfusionRecord.Status.COMPLETED
    )
    row.save(update_fields=["ended_at", "during_vitals", "post_vitals", "status", "updated_at"])

    comp = BloodComponent.objects.select_for_update().get(pk=row.issue.component_id)
    comp.status = BloodComponent.Status.TRANSFUSED
    comp.save(update_fields=["status", "updated_at"])

    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="blood_bank.transfusion.completed",
        result="success",
        resource_type="transfusion_record",
        resource_id=row.pk,
        metadata={"status": row.status},
    )
    return row


@transaction.atomic
def record_reaction(*, facility, transfusion_id, severity: str, reaction_type: str, symptoms: str,
                    action_taken: str, actor, stop_transfusion: bool = False, occurred_at=None,
                    request=None) -> TransfusionReaction:
    row = TransfusionRecord.objects.select_for_update().select_related("issue__component").filter(
        pk=transfusion_id, facility=facility
    ).first()
    if not row:
        raise BloodBankError("Transfusion record not found.")
    rt = (reaction_type or "").strip()
    sym = (symptoms or "").strip()
    act = (action_taken or "").strip()
    if not rt or not sym or not act:
        raise BloodBankError("Reaction type, symptoms, and action taken are required.")
    when = occurred_at or timezone.now()
    reaction = TransfusionReaction.objects.create(
        tenant=facility.tenant,
        facility=facility,
        transfusion=row,
        severity=severity,
        reaction_type=rt[:120],
        symptoms=sym,
        action_taken=act,
        occurred_at=when,
        reported_by=actor,
    )
    if stop_transfusion and row.status == TransfusionRecord.Status.IN_PROGRESS:
        row.status = TransfusionRecord.Status.STOPPED_REACTION
        row.ended_at = when
        row.save(update_fields=["status", "ended_at", "updated_at"])
        comp = BloodComponent.objects.select_for_update().get(pk=row.issue.component_id)
        comp.status = BloodComponent.Status.TRANSFUSED
        comp.save(update_fields=["status", "updated_at"])

    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="blood_bank.reaction.reported",
        result="success",
        resource_type="transfusion_reaction",
        resource_id=reaction.pk,
        metadata={"severity": severity},
    )
    return reaction
