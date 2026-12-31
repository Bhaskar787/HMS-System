import calendar
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.core.audit import record_security_event
from apps.core.models import Department
from apps.core.services import next_number
from apps.identity.models import StaffProfile

from .models import (
    AttendanceLog,
    ClinicalPrivilege,
    CredentialRecord,
    DutyRoster,
    PayRun,
    Payslip,
    PayStructure,
    PayrollConfig,
    ShiftTemplate,
    StaffClearance,
)

CENT = Decimal("0.01")


class HrError(Exception):
    pass


class HrConflict(HrError):
    pass


def _decimal(value, label: str, *, allow_zero: bool = True) -> Decimal:
    try:
        dec = Decimal(str(value))
    except InvalidOperation:
        raise HrError(f"Enter a valid number for {label}.")
    if not dec.is_finite() or dec < 0 or (not allow_zero and dec == 0):
        raise HrError(f"{label} must be {'non-negative' if allow_zero else 'positive'}.")
    return dec


def _staff_in_facility(facility, staff_id=None, staff_code: str = "") -> StaffProfile:
    qs = StaffProfile.objects.filter(facility=facility)
    if staff_id:
        row = qs.filter(pk=staff_id).first()
    elif staff_code:
        row = qs.filter(staff_code=staff_code.strip()).first()
    else:
        row = None
    if not row:
        raise HrError("Staff profile not found at this facility.")
    return row


@transaction.atomic
def create_credential(*, facility, staff_id, council: str, registration_number: str,
                      issued_date, expiry_date=None, council_name: str = "", notes: str = "") -> CredentialRecord:
    staff = _staff_in_facility(facility, staff_id=staff_id)
    reg = (registration_number or "").strip()
    if not reg:
        raise HrError("Registration number is required.")
    if expiry_date and expiry_date < issued_date:
        raise HrError("Expiry date cannot precede issued date.")
    if CredentialRecord.objects.filter(facility=facility, council=council, registration_number=reg).exists():
        raise HrConflict("This council registration number is already recorded at this facility.")
    return CredentialRecord.objects.create(
        tenant=facility.tenant,
        facility=facility,
        staff=staff,
        council=council,
        council_name=(council_name or "").strip(),
        registration_number=reg,
        issued_date=issued_date,
        expiry_date=expiry_date,
        notes=(notes or "").strip()[:300],
    )


@transaction.atomic
def verify_credential(*, facility, credential_id, verification_status: str, actor,
                      notes: str = "", request=None) -> CredentialRecord:
    row = CredentialRecord.objects.select_for_update().filter(pk=credential_id, facility=facility).first()
    if not row:
        raise HrError("Credential record not found.")
    if verification_status not in (
        CredentialRecord.VerificationStatus.VERIFIED,
        CredentialRecord.VerificationStatus.REJECTED,
        CredentialRecord.VerificationStatus.EXPIRED,
    ):
        raise HrError("Invalid verification status.")
    row.verification_status = verification_status
    row.verified_by = actor
    row.verified_at = timezone.now()
    if notes.strip():
        row.notes = notes.strip()[:300]
    row.save(update_fields=["verification_status", "verified_by", "verified_at", "notes", "updated_at"])
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="hr.credential.verified",
        result="success",
        resource_type="credential_record",
        resource_id=row.pk,
        metadata={"verification_status": verification_status},
    )
    return row


@transaction.atomic
def grant_privilege(*, facility, staff_id, privilege_code: str, scope: str, valid_from, actor,
                    valid_to=None, request=None) -> ClinicalPrivilege:
    staff = _staff_in_facility(facility, staff_id=staff_id)
    if staff.status == StaffProfile.Status.LEFT:
        raise HrConflict("Cannot grant clinical privileges to departed staff.")
    code = (privilege_code or "").strip().upper()
    scope_clean = (scope or "").strip()
    if not code or not scope_clean:
        raise HrError("Privilege code and scope are required.")
    if valid_to and valid_to < valid_from:
        raise HrError("Valid-to date cannot precede valid-from date.")
    row = ClinicalPrivilege.objects.create(
        tenant=facility.tenant,
        facility=facility,
        staff=staff,
        privilege_code=code,
        scope=scope_clean[:160],
        granted_by=actor,
        valid_from=valid_from,
        valid_to=valid_to,
    )
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="hr.privilege.granted",
        result="success",
        resource_type="clinical_privilege",
        resource_id=row.pk,
        metadata={"privilege_code": code},
    )
    return row


@transaction.atomic
def revoke_privilege(*, facility, privilege_id, reason: str, actor, request=None) -> ClinicalPrivilege:
    reason_clean = (reason or "").strip()
    if not reason_clean:
        raise HrError("A revocation reason is required.")
    row = ClinicalPrivilege.objects.select_for_update().filter(pk=privilege_id, facility=facility).first()
    if not row:
        raise HrError("Clinical privilege not found.")
    if row.status == ClinicalPrivilege.Status.REVOKED:
        raise HrConflict("Clinical privilege is already revoked.")
    row.status = ClinicalPrivilege.Status.REVOKED
    row.revoked_by = actor
    row.revoked_at = timezone.now()
    row.revoke_reason = reason_clean[:300]
    row.save(update_fields=["status", "revoked_by", "revoked_at", "revoke_reason", "updated_at"])
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="hr.privilege.revoked",
        result="success",
        resource_type="clinical_privilege",
        resource_id=row.pk,
        metadata={"privilege_code": row.privilege_code},
    )
    return row


@transaction.atomic
def save_shift_template(*, facility, code: str, name: str, start_time, end_time,
                        is_active: bool = True) -> ShiftTemplate:
    code_clean = (code or "").strip().upper()
    name_clean = (name or "").strip()
    if not code_clean or not name_clean:
        raise HrError("Shift code and name are required.")
    if start_time == end_time:
        raise HrError("Shift start and end times cannot be identical.")
    if ShiftTemplate.objects.filter(facility=facility, code=code_clean).exists():
        raise HrConflict("A shift template with this code already exists.")
    return ShiftTemplate.objects.create(
        tenant=facility.tenant,
        facility=facility,
        code=code_clean,
        name=name_clean,
        start_time=start_time,
        end_time=end_time,
        is_active=is_active,
    )


def _shift_interval(roster_date: date, shift: ShiftTemplate) -> tuple[datetime, datetime]:
    start_dt = datetime.combine(roster_date, shift.start_time)
    end_date = roster_date + timedelta(days=1) if shift.end_time <= shift.start_time else roster_date
    end_dt = datetime.combine(end_date, shift.end_time)
    return start_dt, end_dt


@transaction.atomic
def assign_duty_roster(*, facility, staff_id, department_id, shift_id, roster_date: date,
                       on_call: bool = False, notes: str = "") -> DutyRoster:
    # Serialize concurrent roster writes for the same staff member
    staff = StaffProfile.objects.select_for_update().filter(pk=staff_id, facility=facility).first()
    if not staff:
        raise HrError("Staff profile not found at this facility.")
    if staff.status == StaffProfile.Status.LEFT:
        raise HrConflict("Departed staff cannot be assigned to a roster.")
    department = Department.objects.filter(pk=department_id, facility=facility, is_active=True).first()
    if not department:
        raise HrError("Choose an active department at this facility.")
    shift = ShiftTemplate.objects.filter(pk=shift_id, facility=facility, is_active=True).first()
    if not shift:
        raise HrError("Choose an active shift template.")

    new_start, new_end = _shift_interval(roster_date, shift)
    neighbors = (
        DutyRoster.objects.select_for_update()
        .select_related("shift")
        .filter(
            facility=facility,
            staff=staff,
            status=DutyRoster.Status.SCHEDULED,
            roster_date__gte=roster_date - timedelta(days=1),
            roster_date__lte=roster_date + timedelta(days=1),
        )
    )
    for existing in neighbors:
        ex_start, ex_end = _shift_interval(existing.roster_date, existing.shift)
        if ex_start < new_end and new_start < ex_end:
            raise HrConflict(
                f"Overlapping shift assignment: {staff.staff_code} already has {existing.shift.code} on {existing.roster_date}."
            )

    return DutyRoster.objects.create(
        tenant=facility.tenant,
        facility=facility,
        staff=staff,
        department=department,
        shift=shift,
        roster_date=roster_date,
        on_call=on_call,
        notes=(notes or "").strip()[:300],
    )


@transaction.atomic
def cancel_duty_roster(*, facility, roster_id) -> DutyRoster:
    row = DutyRoster.objects.select_for_update().filter(pk=roster_id, facility=facility).first()
    if not row:
        raise HrError("Duty roster entry not found.")
    if row.status == DutyRoster.Status.CANCELLED:
        raise HrConflict("Duty roster entry is already cancelled.")
    row.status = DutyRoster.Status.CANCELLED
    row.save(update_fields=["status", "updated_at"])
    return row


@transaction.atomic
def ingest_attendance(*, facility, punch_at, direction: str, source_device: str,
                      staff_id=None, staff_code: str = "", biometric_id: str = "",
                      idempotency_key: str = "") -> tuple[AttendanceLog, bool]:
    key = (idempotency_key or "").strip()
    if key:
        existing = AttendanceLog.objects.filter(facility=facility, idempotency_key=key).first()
        if existing:
            return existing, False

    lookup_code = (staff_code or "").strip() or (biometric_id or "").strip()
    staff = _staff_in_facility(facility, staff_id=staff_id, staff_code=lookup_code)
    device = (source_device or "").strip()
    if not device:
        raise HrError("Source device is required.")

    existing_punch = AttendanceLog.objects.filter(
        facility=facility, staff=staff, punch_at=punch_at, direction=direction
    ).first()
    if existing_punch:
        return existing_punch, False

    try:
        with transaction.atomic():
            row = AttendanceLog.objects.create(
                tenant=facility.tenant,
                facility=facility,
                staff=staff,
                biometric_id=(biometric_id or "").strip(),
                punch_at=punch_at,
                direction=direction,
                source_device=device[:80],
                idempotency_key=key[:120],
            )
            return row, True
    except IntegrityError:
        existing = (
            AttendanceLog.objects.filter(facility=facility, idempotency_key=key).first()
            if key
            else None
        ) or AttendanceLog.objects.filter(
            facility=facility, staff=staff, punch_at=punch_at, direction=direction
        ).first()
        if existing:
            return existing, False
        raise


@transaction.atomic
def save_payroll_config(*, facility, currency: str = "NPR", ssf_base: str = PayrollConfig.SsfBase.BASIC,
                        ssf_employee_percent=Decimal("0.000"), ssf_employer_percent=Decimal("0.000"),
                        tax_brackets=None, allowance_components=None) -> PayrollConfig:
    emp_pct = _decimal(ssf_employee_percent, "SSF employee %")
    er_pct = _decimal(ssf_employer_percent, "SSF employer %")
    if emp_pct > 100 or er_pct > 100:
        raise HrError("SSF percentages cannot exceed 100%.")

    normalized_brackets = []
    prev_up_to = Decimal("0.00")
    saw_unbounded = False
    for bracket in tax_brackets or []:
        if saw_unbounded:
            raise HrError("Unbounded tax bracket (up_to=null) must be the final bracket.")
        rate = _decimal(bracket.get("rate_percent", 0), "tax rate %")
        if rate > 100:
            raise HrError("Tax rate percentage cannot exceed 100%.")
        up_to_raw = bracket.get("up_to")
        if up_to_raw is None or up_to_raw == "":
            saw_unbounded = True
            normalized_brackets.append({"up_to": None, "rate_percent": str(rate)})
        else:
            up_to = _decimal(up_to_raw, "tax bracket upper limit", allow_zero=False)
            if up_to <= prev_up_to:
                raise HrError("Tax bracket upper limits must be strictly increasing.")
            prev_up_to = up_to
            normalized_brackets.append({"up_to": str(up_to), "rate_percent": str(rate)})

    normalized_allowances = []
    seen_codes = set()
    for comp in allowance_components or []:
        code = str(comp.get("code") or "").strip().upper()
        name = str(comp.get("name") or "").strip()
        if not code or not name:
            raise HrError("Each allowance component requires a code and name.")
        if code in seen_codes:
            raise HrError(f"Duplicate allowance code '{code}'.")
        seen_codes.add(code)
        normalized_allowances.append({"code": code, "name": name})

    cfg = PayrollConfig.objects.select_for_update().filter(facility=facility).first()
    if cfg is None:
        cfg = PayrollConfig(tenant=facility.tenant, facility=facility)
    cfg.currency = (currency or "NPR").strip().upper()[:10]
    cfg.ssf_base = ssf_base
    cfg.ssf_employee_percent = emp_pct
    cfg.ssf_employer_percent = er_pct
    cfg.tax_brackets = normalized_brackets
    cfg.allowance_components = normalized_allowances
    cfg.save()
    return cfg


def _normalize_money_map(raw: dict, label: str) -> dict[str, str]:
    out = {}
    for key, val in (raw or {}).items():
        code = str(key).strip().upper()
        if not code:
            raise HrError(f"Blank code in {label}.")
        amount = _decimal(val, f"{label} ({code})").quantize(CENT, rounding=ROUND_HALF_UP)
        out[code] = str(amount)
    return out


@transaction.atomic
def save_pay_structure(*, facility, staff_id, effective_from: date, basic_salary,
                       allowances=None, deductions=None, is_active: bool = True) -> PayStructure:
    staff = _staff_in_facility(facility, staff_id=staff_id)
    basic = _decimal(basic_salary, "basic salary").quantize(CENT, rounding=ROUND_HALF_UP)
    norm_allow = _normalize_money_map(allowances or {}, "allowances")
    norm_ded = _normalize_money_map(deductions or {}, "deductions")
    row, _ = PayStructure.objects.update_or_create(
        facility=facility,
        staff=staff,
        effective_from=effective_from,
        defaults={
            "tenant": facility.tenant,
            "basic_salary": basic,
            "allowances": norm_allow,
            "deductions": norm_ded,
            "is_active": is_active,
        },
    )
    return row


def _progressive_tax(taxable_income: Decimal, brackets: list[dict]) -> Decimal:
    if taxable_income <= 0 or not brackets:
        return Decimal("0.00")
    total_tax = Decimal("0.00")
    lower = Decimal("0.00")
    for bracket in brackets:
        rate = Decimal(str(bracket["rate_percent"])) / Decimal("100")
        up_to_raw = bracket.get("up_to")
        if up_to_raw is None:
            slice_amount = max(Decimal("0.00"), taxable_income - lower)
            total_tax += slice_amount * rate
            break
        upper = Decimal(str(up_to_raw))
        if taxable_income <= lower:
            break
        slice_amount = min(taxable_income, upper) - lower
        if slice_amount > 0:
            total_tax += slice_amount * rate
        lower = upper
    return total_tax.quantize(CENT, rounding=ROUND_HALF_UP)


@transaction.atomic
def create_payrun(*, facility, period_year: int, period_month: int, actor, request=None) -> PayRun:
    if not PayrollConfig.objects.filter(facility=facility).exists():
        raise HrError("Configure facility payroll settings before creating a pay run.")
    if period_month < 1 or period_month > 12:
        raise HrError("Payroll month must be between 1 and 12.")
    if PayRun.objects.filter(facility=facility, period_year=period_year, period_month=period_month).exists():
        raise HrConflict("A payroll run already exists for that period at this facility.")
    seq = next_number(scope=facility.code, series_type=f"PAY-{period_year}")
    run_number = f"PAY-{period_year}-{seq:05d}"
    row = PayRun.objects.create(
        tenant=facility.tenant,
        facility=facility,
        run_number=run_number,
        period_year=period_year,
        period_month=period_month,
    )
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="hr.payrun.created",
        result="success",
        resource_type="payrun",
        resource_id=row.pk,
        metadata={"run_number": row.run_number},
    )
    return row


@transaction.atomic
def calculate_payrun(*, facility, payrun_id, actor, request=None) -> PayRun:
    run = PayRun.objects.select_for_update().filter(pk=payrun_id, facility=facility).first()
    if not run:
        raise HrError("Payroll run not found.")
    if run.status in (PayRun.Status.APPROVED, PayRun.Status.FINALISED):
        raise HrConflict(f"Cannot recalculate a payroll run that is '{run.status}'.")
    cfg = PayrollConfig.objects.filter(facility=facility).first()
    if not cfg:
        raise HrError("Configure facility payroll settings before calculating.")

    last_day = date(run.period_year, run.period_month, calendar.monthrange(run.period_year, run.period_month)[1])
    run.payslips.all().delete()

    staff_rows = StaffProfile.objects.filter(facility=facility, status=StaffProfile.Status.ACTIVE).order_by("staff_code")
    total_gross = Decimal("0.00")
    total_ded = Decimal("0.00")
    total_net = Decimal("0.00")

    for staff in staff_rows:
        structure = (
            PayStructure.objects.filter(
                facility=facility, staff=staff, is_active=True, effective_from__lte=last_day
            )
            .order_by("-effective_from")
            .first()
        )
        if not structure:
            continue
        basic = structure.basic_salary.quantize(CENT, rounding=ROUND_HALF_UP)
        allow_total = sum((Decimal(str(v)) for v in structure.allowances.values()), Decimal("0.00")).quantize(
            CENT, rounding=ROUND_HALF_UP
        )
        gross = (basic + allow_total).quantize(CENT, rounding=ROUND_HALF_UP)
        ssf_base_amt = gross if cfg.ssf_base == PayrollConfig.SsfBase.GROSS else basic
        ssf_emp = (ssf_base_amt * cfg.ssf_employee_percent / Decimal("100")).quantize(CENT, rounding=ROUND_HALF_UP)
        ssf_er = (ssf_base_amt * cfg.ssf_employer_percent / Decimal("100")).quantize(CENT, rounding=ROUND_HALF_UP)
        taxable = max(Decimal("0.00"), gross - ssf_emp)
        tax = _progressive_tax(taxable, cfg.tax_brackets)
        other_ded = sum((Decimal(str(v)) for v in structure.deductions.values()), Decimal("0.00")).quantize(
            CENT, rounding=ROUND_HALF_UP
        )
        ded_total = (ssf_emp + tax + other_ded).quantize(CENT, rounding=ROUND_HALF_UP)
        net = max(Decimal("0.00"), gross - ded_total).quantize(CENT, rounding=ROUND_HALF_UP)

        Payslip.objects.create(
            tenant=facility.tenant,
            facility=facility,
            payrun=run,
            staff=staff,
            pay_structure=structure,
            basic_salary=basic,
            allowances_breakdown=structure.allowances,
            allowances_total=allow_total,
            gross_pay=gross,
            ssf_employee=ssf_emp,
            ssf_employer=ssf_er,
            income_tax=tax,
            other_deductions=other_ded,
            total_deductions=ded_total,
            net_pay=net,
        )
        total_gross += gross
        total_ded += ded_total
        total_net += net

    run.status = PayRun.Status.CALCULATED
    run.total_gross = total_gross.quantize(CENT, rounding=ROUND_HALF_UP)
    run.total_deductions = total_ded.quantize(CENT, rounding=ROUND_HALF_UP)
    run.total_net = total_net.quantize(CENT, rounding=ROUND_HALF_UP)
    run.calculated_by = actor
    run.calculated_at = timezone.now()
    run.save()
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="hr.payrun.calculated",
        result="success",
        resource_type="payrun",
        resource_id=run.pk,
        metadata={"run_number": run.run_number, "total_net": str(run.total_net)},
    )
    return run


@transaction.atomic
def approve_payrun(*, facility, payrun_id, actor, request=None) -> PayRun:
    run = PayRun.objects.select_for_update().filter(pk=payrun_id, facility=facility).first()
    if not run:
        raise HrError("Payroll run not found.")
    if run.status != PayRun.Status.CALCULATED:
        raise HrConflict("Only calculated payroll runs can be approved.")
    if run.calculated_by_id is not None and actor is not None and run.calculated_by_id == actor.pk:
        raise HrConflict("Segregation of duties: the payroll calculator cannot approve the pay run.")
    run.status = PayRun.Status.APPROVED
    run.approved_by = actor
    run.approved_at = timezone.now()
    run.save()
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="hr.payrun.approved",
        result="success",
        resource_type="payrun",
        resource_id=run.pk,
        metadata={"run_number": run.run_number},
    )
    return run


@transaction.atomic
def finalise_payrun(*, facility, payrun_id, actor, request=None) -> PayRun:
    run = PayRun.objects.select_for_update().filter(pk=payrun_id, facility=facility).first()
    if not run:
        raise HrError("Payroll run not found.")
    if run.status == PayRun.Status.FINALISED:
        raise HrConflict("Payroll run is already finalised.")
    if run.status not in (PayRun.Status.CALCULATED, PayRun.Status.APPROVED):
        raise HrConflict("Calculate the payroll run before finalising.")
    if run.calculated_by_id is not None and actor is not None and run.calculated_by_id == actor.pk:
        raise HrConflict("Segregation of duties: the payroll calculator cannot finalise the pay run.")
    run.status = PayRun.Status.FINALISED
    run.finalised_by = actor
    run.finalised_at = timezone.now()
    run.save()
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="hr.payrun.finalised",
        result="success",
        resource_type="payrun",
        resource_id=run.pk,
        metadata={"run_number": run.run_number},
    )
    return run


@transaction.atomic
def initiate_clearance(*, facility, staff_id, actor, notes: str = "", request=None) -> StaffClearance:
    staff = _staff_in_facility(facility, staff_id=staff_id)
    if StaffClearance.objects.filter(facility=facility, staff=staff, status=StaffClearance.Status.IN_PROGRESS).exists():
        raise HrConflict("An offboarding clearance checklist is already in progress for this staff member.")
    row = StaffClearance.objects.create(
        tenant=facility.tenant,
        facility=facility,
        staff=staff,
        initiated_by=actor,
        initiated_at=timezone.now(),
        notes=(notes or "").strip(),
    )
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="hr.clearance.initiated",
        result="success",
        resource_type="staff_clearance",
        resource_id=row.pk,
        metadata={"staff_code": staff.staff_code},
    )
    return row


@transaction.atomic
def update_clearance(*, facility, clearance_id, privileges_revoked=None, handover_completed=None,
                     assets_returned=None, accounts_settled=None, notes=None) -> StaffClearance:
    row = StaffClearance.objects.select_for_update().filter(pk=clearance_id, facility=facility).first()
    if not row:
        raise HrError("Staff clearance record not found.")
    if row.status == StaffClearance.Status.CLEARED:
        raise HrConflict("Completed clearance cannot be modified.")
    if privileges_revoked is not None:
        row.privileges_revoked = bool(privileges_revoked)
    if handover_completed is not None:
        row.handover_completed = bool(handover_completed)
    if assets_returned is not None:
        row.assets_returned = bool(assets_returned)
    if accounts_settled is not None:
        row.accounts_settled = bool(accounts_settled)
    if notes is not None:
        row.notes = notes.strip()
    row.save()
    return row


@transaction.atomic
def complete_clearance(*, facility, clearance_id, actor, request=None) -> StaffClearance:
    row = StaffClearance.objects.select_for_update().select_related("staff").filter(
        pk=clearance_id, facility=facility
    ).first()
    if not row:
        raise HrError("Staff clearance record not found.")
    if row.status == StaffClearance.Status.CLEARED:
        raise HrConflict("Staff clearance is already completed.")
    active_privs = ClinicalPrivilege.objects.filter(
        facility=facility, staff=row.staff, status=ClinicalPrivilege.Status.ACTIVE
    ).count()
    if active_privs:
        raise HrConflict(f"Revoke {active_privs} active clinical privilege(s) before completing clearance.")
    if not (row.privileges_revoked and row.handover_completed and row.assets_returned and row.accounts_settled):
        raise HrConflict("All offboarding checklist items must be completed before marking cleared.")
    row.status = StaffClearance.Status.CLEARED
    row.cleared_by = actor
    row.cleared_at = timezone.now()
    row.save(update_fields=["status", "cleared_by", "cleared_at", "updated_at"])
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="hr.clearance.completed",
        result="success",
        resource_type="staff_clearance",
        resource_id=row.pk,
        metadata={"staff_code": row.staff.staff_code},
    )
    return row
