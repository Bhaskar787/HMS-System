"""P3 Portal services: online payment / IP deposit top-up, live e-token queue, tele-consults, share links."""
import hashlib
import secrets
from datetime import timedelta
from decimal import Decimal
from urllib.parse import urlparse

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from rest_framework.exceptions import APIException, NotFound, ValidationError

from apps.billing import cashdesk, money, selectors as billing_selectors
from apps.billing.base import BillingConflict, BillingError, fingerprint, hold_modules, lock_patient, replay
from apps.billing.gateways import GATEWAYS
from apps.billing.invoices import number_for
from apps.billing.models import DepositEntry, Invoice, Receipt, ReceiptTender
from apps.core.audit import record_security_event
from apps.core.modules import is_module_enabled
from apps.emr.models import Diagnosis, Encounter
from apps.ipd.models import Admission
from apps.patients.models import Consent, Patient
from apps.queue.models import WalkInTicket
from apps.queue.services import ticket_status
from apps.scheduling.models import Appointment

from .access import portal_facility
from .lab_reports import detail as lab_report_detail, reports_available, visible_versions
from .models import RecordShareLink, SyntheticPortalProvenance, TeleconsultSession


class PortalPaymentUnavailable(APIException):
    status_code = 503
    default_detail = "Online payment gateway is not connected. Pay at the hospital counter."
    default_code = "portal_payment_unavailable"


class PortalConflict(Exception):
    """Rule conflict in P3 portal operation."""


def _audit(request, actor, facility, action: str, resource_type: str, resource_id, **metadata):
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action=action,
        result="success",
        resource_type=resource_type,
        resource_id=resource_id,
        metadata=metadata,
    )


def _demo_gateway_enabled() -> bool:
    return getattr(settings, "PAYMENT_MODE", "off") == "demo"


def _validate_gateway(gateway_code: str) -> str:
    code = (gateway_code or "").strip().lower()
    if code not in GATEWAYS:
        raise ValidationError({"gateway": "Choose a supported payment gateway."})
    if not _demo_gateway_enabled():
        raise PortalPaymentUnavailable(f"{GATEWAYS[code].name} is not connected. Pay at the hospital counter.")
    return code


def _deterministic_tx_ref(gateway: str, key: str) -> str:
    digest = hashlib.sha256(f"{gateway}:{key}".encode()).hexdigest()[:12].upper()
    return f"PORTAL-{gateway.upper()}-{digest}"


# ---------------------------------------------------------------- Online payments & IP deposit top-up

def billing_overview(facility, account) -> dict:
    billing_on = is_module_enabled(facility, "billing")
    deposits_on = is_module_enabled(facility, "deposits")
    invoices_data = []
    if billing_on:
        qs = (
            billing_selectors.with_balances(
                Invoice.objects.filter(
                    facility=facility,
                    patient_id=account.patient_id,
                    status=Invoice.Status.FINALISED,
                )
            )
            .order_by("-finalised_at", "-created_at")[:50]
        )
        for inv in qs:
            invoices_data.append({
                "id": inv.pk,
                "number": inv.number,
                "kind": inv.kind,
                "finalised_at": inv.finalised_at,
                "total": str(inv.total),
                "credited": str(inv.credited),
                "paid": str(inv.paid),
                "balance": str(inv.balance),
            })

    deposit_balance = (
        str(billing_selectors.deposit_balance(facility, account.patient_id)) if deposits_on else "0.00"
    )
    deposit_available = (
        str(billing_selectors.deposit_available(facility, account.patient_id)) if deposits_on else "0.00"
    )
    admission = (
        Admission.objects.filter(facility=facility, patient_id=account.patient_id, status=Admission.Status.ADMITTED)
        .select_related("encounter")
        .first()
    )
    receipts_data = []
    if billing_on or deposits_on:
        for r in (
            Receipt.objects.filter(facility=facility, patient_id=account.patient_id)
            .select_related("invoice")
            .order_by("-created_at")[:30]
        ):
            receipts_data.append({
                "id": r.pk,
                "number": r.number,
                "kind": r.kind,
                "amount": str(r.amount),
                "to_invoice": str(r.to_invoice),
                "to_deposit": str(r.to_deposit),
                "invoice_number": r.invoice.number if r.invoice else "",
                "note": r.note,
                "created_at": r.created_at,
            })

    demo_on = _demo_gateway_enabled()
    return {
        "billing_enabled": billing_on,
        "deposits_enabled": deposits_on,
        "online_payments_enabled": (billing_on or deposits_on) and demo_on,
        "payment_mode": getattr(settings, "PAYMENT_MODE", "off"),
        "gateways": [
            {"code": gw.code, "name": gw.name, "is_enabled": demo_on}
            for gw in GATEWAYS.values()
        ],
        "deposit_balance": deposit_balance,
        "deposit_available": deposit_available,
        "active_admission": (
            {
                "id": admission.pk,
                "number": admission.encounter.number,
                "admitted_at": admission.admitted_at,
            }
            if admission
            else None
        ),
        "invoices": invoices_data,
        "receipts": receipts_data,
    }


@transaction.atomic
def pay_invoice_online(*, account, invoice_id, gateway: str, amount: Decimal, key: str, request=None) -> tuple[Receipt, bool]:
    facility = portal_facility("billing", lock=True)
    code = _validate_gateway(gateway)
    if amount <= money.ZERO:
        raise ValidationError({"amount": "Enter an amount above zero."})
    invoice = Invoice.objects.filter(
        pk=invoice_id,
        facility=facility,
        patient_id=account.patient_id,
        status=Invoice.Status.FINALISED,
    ).first()
    if invoice is None:
        raise NotFound("Invoice not found.")
    ref = _deterministic_tx_ref(code, key)
    try:
        receipt, created = cashdesk.take_payment(
            facility=facility,
            invoice_id=invoice.pk,
            tenders=[{"method": ReceiptTender.Method.QR, "amount": amount, "reference": ref}],
            key=key,
            user=account.user,
            at_counter=False,
            note=f"Portal online payment ({code})",
            request=request,
        )
    except BillingConflict as exc:
        raise PortalConflict(str(exc)) from exc
    except BillingError as exc:
        raise ValidationError({"detail": str(exc)}) from exc
    _audit(request, account.user, facility, "portal.invoice.paid", "receipt", receipt.pk,
           gateway=code, created=created)
    return receipt, created


@transaction.atomic
def topup_deposit_online(*, account, gateway: str, amount: Decimal, key: str, note: str = "", request=None) -> tuple[Receipt, bool]:
    facility = portal_facility("deposits", lock=True)
    code = _validate_gateway(gateway)
    if amount <= money.ZERO:
        raise ValidationError({"amount": "Enter an amount above zero."})
    hold_modules(facility, "deposits")
    try:
        patient = lock_patient(account.patient_id)
    except BillingError as exc:
        raise PortalConflict(str(exc)) from exc

    print_ = fingerprint("portal_deposit", str(patient.pk), code, str(amount))
    try:
        if done := replay(Receipt, facility, key, print_):
            return done, False
    except BillingConflict as exc:
        raise PortalConflict(str(exc)) from exc

    number, _ = number_for(facility, Receipt.PREFIX[Receipt.Kind.DEPOSIT])
    ref = _deterministic_tx_ref(code, key)
    clean_note = (note or f"Portal IP deposit top-up ({code})").strip()[:250]
    receipt = Receipt.objects.create(
        facility=facility,
        number=number,
        kind=Receipt.Kind.DEPOSIT,
        patient=patient,
        shift=None,
        amount=amount,
        cash=money.ZERO,
        to_invoice=money.ZERO,
        to_deposit=amount,
        note=clean_note,
        request_key=key,
        fingerprint=print_,
        created_by=account.user,
    )
    ReceiptTender.objects.create(
        facility=facility,
        receipt=receipt,
        method=ReceiptTender.Method.QR,
        amount=amount,
        reference=ref,
        created_by=account.user,
    )
    DepositEntry.objects.create(
        facility=facility,
        patient=patient,
        kind=DepositEntry.Kind.RECEIVED,
        amount=amount,
        receipt=receipt,
        created_by=account.user,
    )
    _audit(request, account.user, facility, "portal.deposit.topped_up", "receipt", receipt.pk,
           gateway=code, amount=str(amount))
    return receipt, True


# ---------------------------------------------------------------- Live e-Token queue position

def patient_queue_tokens(facility, patient) -> list[dict]:
    tickets = (
        WalkInTicket.objects.filter(
            facility=facility,
            patient=patient,
            status__in=WalkInTicket.ACTIVE,
        )
        .select_related("department", "practitioner__staff", "schedule")
        .order_by("session_date", "session_start_at", "token_number")
    )
    rows = []
    for ticket in tickets:
        info = ticket_status(ticket)
        rows.append({
            "id": ticket.pk,
            "token": ticket.token,
            "status": ticket.status,
            "status_text": info["status_text"],
            "department": ticket.department.name,
            "doctor": ticket.practitioner.staff.full_name,
            "room": ticket.room or ticket.schedule.room or "Counter",
            "session_date": ticket.session_date,
            "session_start_at": ticket.session_start_at,
            "session_end_at": ticket.session_end_at,
            "now_serving": info["now_serving"],
            "people_ahead": info["people_ahead"],
            "estimated_wait_minutes": info["estimated_wait_minutes"],
            "checked_at": info["checked_at"],
        })
    return rows


# ---------------------------------------------------------------- Tele-consultation links

def teleconsult_state(session: TeleconsultSession, now=None) -> tuple[bool, object, object]:
    now = now or timezone.now()
    appt = session.appointment
    opens_at = appt.slot.start_at - timedelta(minutes=session.join_window_minutes_before)
    closes_at = appt.slot.end_at + timedelta(minutes=session.join_window_minutes_after)
    can_join = (
        appt.status in (Appointment.Status.BOOKED, Appointment.Status.CHECKED_IN, Appointment.Status.IN_CONSULTATION)
        and session.status in (TeleconsultSession.Status.SCHEDULED, TeleconsultSession.Status.LIVE)
        and opens_at <= now <= closes_at
    )
    return can_join, opens_at, closes_at


def _validate_teleconsult_url(url: str) -> str:
    clean = (url or "").strip()
    parsed = urlparse(clean)
    if parsed.scheme not in ("https", "http") or not parsed.netloc:
        raise ValidationError({"teleconsult_url": "Provide a valid http(s) tele-consultation URL."})
    if not settings.DEBUG and parsed.scheme != "https":
        raise ValidationError({"teleconsult_url": "Tele-consultation URLs must use HTTPS."})
    return clean


@transaction.atomic
def attach_teleconsult_session(*, facility, appointment_id, teleconsult_url: str, status: str = "scheduled",
                               join_window_minutes_before: int = 15, join_window_minutes_after: int = 30,
                               user, request=None) -> TeleconsultSession:
    appointment = (
        Appointment.objects.select_for_update()
        .select_related("slot")
        .filter(pk=appointment_id, slot__facility=facility)
        .first()
    )
    if appointment is None:
        raise NotFound("Appointment not found at this facility.")
    if appointment.status not in (
        Appointment.Status.BOOKED,
        Appointment.Status.CHECKED_IN,
        Appointment.Status.IN_CONSULTATION,
    ):
        raise PortalConflict("Tele-consultation links can only be attached to active booked appointments.")
    clean_url = _validate_teleconsult_url(teleconsult_url)
    now = timezone.now()
    session, _ = TeleconsultSession.objects.update_or_create(
        appointment=appointment,
        defaults={
            "tenant_id": facility.tenant_id,
            "facility": facility,
            "teleconsult_url": clean_url,
            "status": status,
            "join_window_minutes_before": join_window_minutes_before,
            "join_window_minutes_after": join_window_minutes_after,
            "started_at": now if status == TeleconsultSession.Status.LIVE else None,
            "ended_at": now if status == TeleconsultSession.Status.ENDED else None,
            "created_by": user,
            "updated_by": user,
        },
    )
    _audit(request, user, facility, "portal.teleconsult.configured", "teleconsult_session", session.pk,
           appointment_id=appointment.pk, status=status)
    return session


# ---------------------------------------------------------------- Record Share Links

def _hash_share_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode()).hexdigest()


@transaction.atomic
def create_share_link(*, facility, account, scope: str, expires_in_hours: int = 24, recipient_label: str = "", request=None):
    if scope not in RecordShareLink.Scope.values:
        raise ValidationError({"scope": "Choose 'summary' or 'reports'."})
    if expires_in_hours < 1 or expires_in_hours > 72:
        raise ValidationError({"expires_in_hours": "Expiry must be between 1 and 72 hours."})
    raw_token = secrets.token_urlsafe(32)
    link = RecordShareLink.objects.create(
        facility=facility,
        patient=account.patient,
        account=account,
        token_hash=_hash_share_token(raw_token),
        token_prefix=raw_token[:8],
        scope=scope,
        recipient_label=(recipient_label or "").strip(),
        expires_at=timezone.now() + timedelta(hours=expires_in_hours),
        created_by=account.user,
    )
    _audit(request, account.user, facility, "portal.share_link.created", "record_share_link", link.pk, scope=scope)
    return link, raw_token


@transaction.atomic
def revoke_share_link(*, facility, account, link_id, request=None) -> RecordShareLink:
    link = RecordShareLink.objects.select_for_update().filter(
        pk=link_id, facility=facility, patient_id=account.patient_id
    ).first()
    if link is None:
        raise NotFound("Share link not found.")
    if link.revoked_at is None:
        link.revoked_at = timezone.now()
        link.updated_by = account.user
        link.save(update_fields=["revoked_at", "updated_by", "updated_at"])
        _audit(request, account.user, facility, "portal.share_link.revoked", "record_share_link", link.pk)
    return link


@transaction.atomic
def resolve_shared_record(*, facility, raw_token: str, request=None) -> dict:
    if not raw_token or len(raw_token) < 16:
        raise NotFound("Share link is invalid, expired, or has been revoked.")
    now = timezone.now()
    link = (
        RecordShareLink.objects.select_for_update()
        .select_related("patient", "account")
        .filter(facility=facility, token_hash=_hash_share_token(raw_token))
        .first()
    )
    if (
        link is None
        or link.revoked_at is not None
        or link.expires_at <= now
        or not link.account.is_active
        or link.patient.status == Patient.Status.MERGED
        or link.patient.is_restricted
    ):
        raise NotFound("Share link is invalid, expired, or has been revoked.")

    RecordShareLink.objects.filter(pk=link.pk).update(
        access_count=F("access_count") + 1,
        last_accessed_at=now,
    )

    patient = link.patient
    payload = {
        "scope": link.scope,
        "recipient_label": link.recipient_label,
        "expires_at": link.expires_at,
        "patient": {
            "name": patient.name,
            "uhid": patient.uhid,
            "sex": patient.sex,
            "dob": patient.dob,
        },
        "encounters": [],
        "reports": [],
    }

    if link.scope == RecordShareLink.Scope.SUMMARY:
        encounters = (
            Encounter.objects.filter(facility=facility, patient=patient)
            .exclude(status=Encounter.Status.CANCELLED)
            .select_related("department", "practitioner__staff")
            .order_by("-opened_at")[:10]
        )
        enc_list = list(encounters)
        dx_by_enc: dict[int, list[dict]] = {}
        for dx in Diagnosis.objects.filter(encounter__in=enc_list, status=Diagnosis.Status.ACTIVE).order_by("created_at"):
            dx_by_enc.setdefault(dx.encounter_id, []).append({
                "icd10_code": dx.code_value,
                "description": dx.code_title or dx.text,
                "is_primary": dx.is_primary,
            })
        payload["encounters"] = [
            {
                "number": enc.number,
                "encounter_type": enc.encounter_type,
                "status": enc.status,
                "department": enc.department.name,
                "practitioner": enc.practitioner.staff.full_name if enc.practitioner else "",
                "opened_at": enc.opened_at,
                "closed_at": enc.closed_at,
                "diagnoses": dx_by_enc.get(enc.pk, []),
            }
            for enc in enc_list
        ]
    elif link.scope == RecordShareLink.Scope.REPORTS:
        if reports_available(request) and Consent.objects.filter(
            patient_id=patient.pk, kind=Consent.Kind.PORTAL_LINK, withdrawn_at__isnull=True
        ).exists():
            provenance = SyntheticPortalProvenance.objects.filter(
                account=link.account,
                account__is_active=True,
                account__is_verified=False,
                account__phone_verified_at__isnull=True,
            ).first()
            if provenance:
                versions = list(
                    visible_versions(facility, link.account, provenance)
                    .order_by("-issued_at", "-id")[:20]
                )
                for ver in versions:
                    info = lab_report_detail(ver)
                    payload["reports"].append({
                        "version": info["version"],
                        "issued_at": info["issued_at"],
                        "report_number": info["report_number"],
                        "accession": info["accession"],
                        "facility": info["facility"],
                        "department": info["department"],
                        "categories": info["categories"],
                        "tests": info["tests"],
                    })

    _audit(request, None, facility, "portal.share_link.viewed", "record_share_link", link.pk, scope=link.scope)
    return payload
