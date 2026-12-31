"""Governed AI Pilots service functions (Slice 4.4)."""
import re
from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.core.audit import record_security_event
from apps.patients.selectors import visible_patient_queryset

from .models import AiAuditLog, AiConsent, AiFacilityConfig, AiSuggestion

VALID_PILOTS = set(AiSuggestion.PilotType.values)


def get_or_default_config(facility) -> AiFacilityConfig | None:
    return AiFacilityConfig.objects.filter(facility=facility).first()


@transaction.atomic
def configure_ai_facility(
    *,
    facility,
    pilots_enabled: bool,
    enabled_pilots: list[str],
    adapter_version: str = "deterministic-rules-v1",
    forecast_window_days: int = 30,
    forecast_horizon_days: int = 14,
    actor=None,
    request=None,
) -> AiFacilityConfig:
    cleaned = []
    for code in enabled_pilots:
        c = str(code).strip()
        if c not in VALID_PILOTS:
            raise ValidationError(f"Unsupported AI pilot '{c}'.")
        if c not in cleaned:
            cleaned.append(c)
    if pilots_enabled and not cleaned:
        raise ValidationError("Enable at least one specific pilot when opting in.")
    if not 1 <= int(forecast_window_days) <= 365:
        raise ValidationError("forecast_window_days must be between 1 and 365.")
    if not 1 <= int(forecast_horizon_days) <= 180:
        raise ValidationError("forecast_horizon_days must be between 1 and 180.")

    cfg, _ = AiFacilityConfig.objects.update_or_create(
        facility=facility,
        defaults={
            "tenant": facility.tenant,
            "pilots_enabled": bool(pilots_enabled),
            "enabled_pilots": cleaned,
            "adapter_version": (adapter_version or "deterministic-rules-v1").strip()[:64],
            "forecast_window_days": int(forecast_window_days),
            "forecast_horizon_days": int(forecast_horizon_days),
        },
    )
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="ai.facility_config.updated",
        result="success",
        resource_type="ai_facility_config",
        resource_id=cfg.pk,
        metadata={"pilots_enabled": cfg.pilots_enabled, "enabled_pilots": cfg.enabled_pilots},
    )
    return cfg


@transaction.atomic
def set_patient_ai_consent(
    *,
    facility,
    patient_id,
    is_granted: bool,
    note: str = "",
    actor=None,
    request=None,
) -> AiConsent:
    patient = visible_patient_queryset(facility).filter(pk=patient_id).first()
    if patient is None:
        raise ValidationError("Select an active visible patient registered at this facility.")
    now = timezone.now()
    consent, _ = AiConsent.objects.select_for_update().get_or_create(
        facility=facility,
        patient=patient,
        defaults={"tenant": facility.tenant, "is_granted": False},
    )
    consent.is_granted = bool(is_granted)
    consent.note = note.strip()[:250]
    if consent.is_granted:
        consent.granted_at = now
        consent.withdrawn_at = None
    else:
        consent.withdrawn_at = now
    consent.save()
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="ai.consent.updated",
        result="success",
        resource_type="ai_consent",
        resource_id=consent.pk,
        metadata={"is_granted": consent.is_granted},
    )
    return consent


def _require_pilot_enabled(facility, pilot_type: str, *, actor=None, patient=None) -> AiFacilityConfig:
    cfg = AiFacilityConfig.objects.filter(facility=facility).first()
    if cfg is None or not cfg.pilots_enabled or pilot_type not in (cfg.enabled_pilots or []):
        AiAuditLog.objects.create(
            tenant=facility.tenant,
            facility=facility,
            patient=patient,
            actor=actor,
            model_version=cfg.adapter_version if cfg else "unconfigured",
            prompt_category=pilot_type,
            consent_checked=False,
            consent_granted=False,
            human_decision=AiAuditLog.HumanDecision.DENIED,
            metadata={"reason": "facility_opt_in_required"},
        )
        raise ValidationError(f"Facility opt-in is required for AI pilot '{pilot_type}'.")
    return cfg


def _require_patient_consent(facility, patient, pilot_type: str, cfg: AiFacilityConfig, *, actor=None):
    consent = AiConsent.objects.filter(facility=facility, patient=patient).first()
    granted = bool(consent and consent.is_granted)
    if not granted:
        AiAuditLog.objects.create(
            tenant=facility.tenant,
            facility=facility,
            patient=patient,
            actor=actor,
            model_version=cfg.adapter_version,
            prompt_category=pilot_type,
            consent_checked=True,
            consent_granted=False,
            human_decision=AiAuditLog.HumanDecision.DENIED,
            metadata={"reason": "patient_consent_required"},
        )
        raise ValidationError("Patient AI opt-in consent is required before generating patient-scoped drafts.")


def generate_consultation_draft(
    *,
    facility,
    encounter_id,
    complaint: str = "",
    actor=None,
    request=None,
) -> AiSuggestion:
    from apps.emr.models import ClinicalNote, Diagnosis, Encounter, Vitals

    visible_patients = visible_patient_queryset(facility)
    encounter = (
        Encounter.objects.filter(pk=encounter_id, facility=facility, patient__in=visible_patients)
        .select_related("patient", "department")
        .first()
    )
    if encounter is None:
        raise ValidationError("Encounter not found for a visible patient at this facility.")

    cfg = _require_pilot_enabled(
        facility, AiSuggestion.PilotType.CONSULTATION_NOTE, actor=actor, patient=encounter.patient
    )
    _require_patient_consent(
        facility, encounter.patient, AiSuggestion.PilotType.CONSULTATION_NOTE, cfg, actor=actor
    )

    with transaction.atomic():
        latest_vitals = Vitals.objects.filter(encounter=encounter).order_by("-taken_at", "-pk").first()
        note = ClinicalNote.objects.filter(encounter=encounter).first()
        diagnoses = list(
            Diagnosis.objects.filter(encounter=encounter, status=Diagnosis.Status.ACTIVE).order_by("-is_primary", "pk")
        )

        vitals_parts = []
        if latest_vitals:
            if latest_vitals.bp_systolic and latest_vitals.bp_diastolic:
                vitals_parts.append(f"BP {latest_vitals.bp_systolic}/{latest_vitals.bp_diastolic} mmHg")
            if latest_vitals.pulse:
                vitals_parts.append(f"Pulse {latest_vitals.pulse} bpm")
            if latest_vitals.temperature_c:
                vitals_parts.append(f"Temp {latest_vitals.temperature_c} C")
            if latest_vitals.spo2:
                vitals_parts.append(f"SpO2 {latest_vitals.spo2}%")
            if latest_vitals.respiratory_rate:
                vitals_parts.append(f"RR {latest_vitals.respiratory_rate}/min")

        subjective = (complaint or (note.chief_complaint if note else "")).strip()
        if note and note.history:
            subjective = f"{subjective}\nHistory: {note.history}".strip()
        objective = "; ".join(vitals_parts) if vitals_parts else "No vitals recorded yet."
        if note and note.examination:
            objective = f"{objective}. Exam: {note.examination}".strip()
        dx_summary = ", ".join(
            f"{d.code_value} {d.code_title}".strip() or d.text for d in diagnoses
        )
        assessment = (note.assessment if note and note.assessment else dx_summary) or "Pending clinician assessment."
        plan = (note.plan if note and note.plan else "Pending clinician sign-off and orders.")

        payload = {
            "encounter_number": encounter.number,
            "requires_clinician_signoff": True,
            "soap": {
                "subjective": subjective or "Not documented yet.",
                "objective": objective,
                "assessment": assessment,
                "plan": plan,
            },
        }
        suggestion = AiSuggestion.objects.create(
            tenant=facility.tenant,
            facility=facility,
            pilot_type=AiSuggestion.PilotType.CONSULTATION_NOTE,
            patient=encounter.patient,
            encounter=encounter,
            adapter_version=cfg.adapter_version,
            requires_human_signoff=True,
            suggested_payload=payload,
        )
        AiAuditLog.objects.create(
            tenant=facility.tenant,
            facility=facility,
            suggestion=suggestion,
            patient=encounter.patient,
            actor=actor,
            model_version=cfg.adapter_version,
            prompt_category=AiSuggestion.PilotType.CONSULTATION_NOTE,
            consent_checked=True,
            consent_granted=True,
            human_decision=AiAuditLog.HumanDecision.GENERATED,
            metadata={"encounter_id": str(encounter.pk)},
        )
        return suggestion


def generate_icd_coding_suggestion(
    *,
    facility,
    encounter_id,
    query_text: str = "",
    actor=None,
    request=None,
) -> AiSuggestion:
    from apps.emr.models import ClinicalNote, Diagnosis, DiagnosisCode, Encounter

    visible_patients = visible_patient_queryset(facility)
    encounter = (
        Encounter.objects.filter(pk=encounter_id, facility=facility, patient__in=visible_patients)
        .select_related("patient")
        .first()
    )
    if encounter is None:
        raise ValidationError("Encounter not found for a visible patient at this facility.")

    cfg = _require_pilot_enabled(
        facility, AiSuggestion.PilotType.ICD_CODING, actor=actor, patient=encounter.patient
    )
    _require_patient_consent(facility, encounter.patient, AiSuggestion.PilotType.ICD_CODING, cfg, actor=actor)

    with transaction.atomic():
        note = ClinicalNote.objects.filter(encounter=encounter).first()
        diagnoses = list(Diagnosis.objects.filter(encounter=encounter, status=Diagnosis.Status.ACTIVE))
        corpus = " ".join(
            filter(
                None,
                [
                    query_text,
                    note.chief_complaint if note else "",
                    note.assessment if note else "",
                    *[d.text for d in diagnoses],
                ],
            )
        )
        tokens = [tok for tok in re.findall(r"[A-Za-z0-9]{3,}", corpus.lower()) if tok not in {"with", "pain", "and", "the", "for"}]

        scored = []
        if tokens:
            for code_row in DiagnosisCode.objects.filter(is_active=True):
                hay = f"{code_row.code} {code_row.title}".lower()
                hits = sum(1 for tok in set(tokens) if tok in hay)
                if hits > 0:
                    scored.append((hits, code_row))
            scored.sort(key=lambda pair: (-pair[0], pair[1].code))

        matches = [
            {
                "diagnosis_code_id": code_row.pk,
                "system": code_row.system,
                "code": code_row.code,
                "title": code_row.title,
                "source": code_row.source,
                "score": hits,
            }
            for hits, code_row in scored[:5]
        ]
        payload = {
            "encounter_number": encounter.number,
            "requires_clinician_signoff": True,
            "source_catalog": "emr.DiagnosisCode",
            "matches": matches,
            "note": "" if matches else "No active codes in the facility DiagnosisCode catalog matched.",
        }
        suggestion = AiSuggestion.objects.create(
            tenant=facility.tenant,
            facility=facility,
            pilot_type=AiSuggestion.PilotType.ICD_CODING,
            patient=encounter.patient,
            encounter=encounter,
            adapter_version=cfg.adapter_version,
            requires_human_signoff=True,
            suggested_payload=payload,
        )
        AiAuditLog.objects.create(
            tenant=facility.tenant,
            facility=facility,
            suggestion=suggestion,
            patient=encounter.patient,
            actor=actor,
            model_version=cfg.adapter_version,
            prompt_category=AiSuggestion.PilotType.ICD_CODING,
            consent_checked=True,
            consent_granted=True,
            human_decision=AiAuditLog.HumanDecision.GENERATED,
            metadata={"encounter_id": str(encounter.pk), "match_count": len(matches)},
        )
        return suggestion


def generate_claim_scrub_suggestion(
    *,
    facility,
    invoice_id,
    actor=None,
    request=None,
) -> AiSuggestion:
    from apps.billing.models import Invoice
    from apps.emr.models import Diagnosis

    visible_patients = visible_patient_queryset(facility)
    invoice = (
        Invoice.objects.filter(pk=invoice_id, facility=facility, patient__in=visible_patients)
        .select_related("patient", "payer", "admission")
        .prefetch_related("lines", "credit_approvals")
        .first()
    )
    if invoice is None:
        raise ValidationError("Invoice not found for a visible patient at this facility.")

    cfg = _require_pilot_enabled(
        facility, AiSuggestion.PilotType.CLAIM_SCRUB, actor=actor, patient=invoice.patient
    )
    _require_patient_consent(facility, invoice.patient, AiSuggestion.PilotType.CLAIM_SCRUB, cfg, actor=actor)

    with transaction.atomic():
        issues = []
        lines = list(invoice.lines.all())
        if not lines:
            issues.append({"severity": "error", "code": "empty_invoice", "message": "Invoice has no billable lines."})
        unpriced = [ln.code for ln in lines if ln.unit_price is None or ln.problem]
        if unpriced:
            issues.append({
                "severity": "error",
                "code": "unpriced_or_blocked_lines",
                "message": f"Lines missing price or with billing problems: {', '.join(unpriced)}.",
            })

        coded_dx_exists = Diagnosis.objects.filter(
            encounter__facility=facility,
            encounter__patient=invoice.patient,
            status=Diagnosis.Status.ACTIVE,
        ).exclude(code_value="").exists()
        if not coded_dx_exists:
            issues.append({
                "severity": "warning",
                "code": "missing_coded_diagnosis",
                "message": "No active coded ICD diagnosis is recorded on facility encounters for this patient.",
            })

        if invoice.payer_id is None:
            issues.append({
                "severity": "info",
                "code": "no_payer_attached",
                "message": "No insurance or corporate payer is attached to this invoice.",
            })
        elif not invoice.credit_approvals.exists() and invoice.discount > 0 and not invoice.discount_reason:
            issues.append({
                "severity": "warning",
                "code": "missing_authorization_note",
                "message": "Discounted payer invoice lacks an authorization or discount reason note.",
            })

        payload = {
            "invoice_id": str(invoice.pk),
            "invoice_status": invoice.status,
            "invoice_number": invoice.number,
            "ready_for_claim": not any(i["severity"] == "error" for i in issues) and coded_dx_exists,
            "issues": issues,
        }
        suggestion = AiSuggestion.objects.create(
            tenant=facility.tenant,
            facility=facility,
            pilot_type=AiSuggestion.PilotType.CLAIM_SCRUB,
            patient=invoice.patient,
            invoice=invoice,
            adapter_version=cfg.adapter_version,
            requires_human_signoff=True,
            suggested_payload=payload,
        )
        AiAuditLog.objects.create(
            tenant=facility.tenant,
            facility=facility,
            suggestion=suggestion,
            patient=invoice.patient,
            actor=actor,
            model_version=cfg.adapter_version,
            prompt_category=AiSuggestion.PilotType.CLAIM_SCRUB,
            consent_checked=True,
            consent_granted=True,
            human_decision=AiAuditLog.HumanDecision.GENERATED,
            metadata={"invoice_id": str(invoice.pk), "issue_count": len(issues)},
        )
        return suggestion


def generate_demand_forecast(*, facility, actor=None, request=None) -> AiSuggestion:
    from apps.stores.models import InventoryItem, StockLedger
    from apps.stores.selectors import stock_on_hand

    cfg = _require_pilot_enabled(facility, AiSuggestion.PilotType.DEMAND_FORECAST, actor=actor)
    with transaction.atomic():
        window_days = cfg.forecast_window_days
        horizon_days = cfg.forecast_horizon_days
        cutoff = timezone.now() - timedelta(days=window_days)

        stock_totals: dict[str, Decimal] = {}
        for row in stock_on_hand(facility, include_expired=False):
            stock_totals[row["item_id"]] = stock_totals.get(row["item_id"], Decimal("0")) + Decimal(row["qty_on_hand"])

        out_rows = (
            StockLedger.objects.filter(
                facility=facility,
                created_at__gte=cutoff,
                movement_type__in=[
                    StockLedger.MovementType.DISPENSE,
                    StockLedger.MovementType.CONSUME,
                    StockLedger.MovementType.ADJUSTMENT,
                ],
                qty_delta__lt=0,
            )
            .values("item_id")
            .annotate(total_out=Sum("qty_delta"))
        )
        consumed_by_item = {str(r["item_id"]): abs(r["total_out"] or Decimal("0")) for r in out_rows}

        items = InventoryItem.objects.filter(
            facility=facility,
            is_active=True,
            category__in=[InventoryItem.Category.DRUG, InventoryItem.Category.REAGENT],
        ).order_by("name")

        forecasts = []
        for item in items:
            item_key = str(item.pk)
            current_stock = stock_totals.get(item_key, Decimal("0.00"))
            total_out = consumed_by_item.get(item_key, Decimal("0.00"))
            daily_avg = (total_out / Decimal(window_days)).quantize(Decimal("0.01"))
            projected_demand = (daily_avg * Decimal(horizon_days)).quantize(Decimal("0.01"))
            projected_remaining = (current_stock - projected_demand).quantize(Decimal("0.01"))
            needs_reorder = current_stock <= item.reorder_level or projected_remaining <= item.reorder_level
            forecasts.append({
                "item_id": item_key,
                "sku": item.sku,
                "name": item.name,
                "category": item.category,
                "current_stock": str(current_stock),
                "reorder_level": str(item.reorder_level),
                "window_consumption": str(total_out),
                "avg_daily_consumption": str(daily_avg),
                "projected_demand": str(projected_demand),
                "projected_remaining": str(projected_remaining),
                "needs_reorder": needs_reorder,
            })

        payload = {
            "window_days": window_days,
            "horizon_days": horizon_days,
            "flagged_count": sum(1 for f in forecasts if f["needs_reorder"]),
            "items": forecasts,
        }
        suggestion = AiSuggestion.objects.create(
            tenant=facility.tenant,
            facility=facility,
            pilot_type=AiSuggestion.PilotType.DEMAND_FORECAST,
            adapter_version=cfg.adapter_version,
            requires_human_signoff=True,
            suggested_payload=payload,
        )
        AiAuditLog.objects.create(
            tenant=facility.tenant,
            facility=facility,
            suggestion=suggestion,
            actor=actor,
            model_version=cfg.adapter_version,
            prompt_category=AiSuggestion.PilotType.DEMAND_FORECAST,
            consent_checked=False,
            consent_granted=False,
            human_decision=AiAuditLog.HumanDecision.GENERATED,
            metadata={"item_count": len(forecasts), "flagged_count": payload["flagged_count"]},
        )
        return suggestion


@transaction.atomic
def review_ai_suggestion(
    *,
    facility,
    suggestion_id,
    decision: str,
    edited_payload: dict | None = None,
    decision_note: str = "",
    actor,
    request=None,
) -> AiSuggestion:
    suggestion = AiSuggestion.objects.select_for_update().filter(pk=suggestion_id, facility=facility).first()
    if suggestion is None:
        raise ValidationError("AI suggestion not found.")
    if suggestion.status != AiSuggestion.Status.PENDING_REVIEW:
        raise ValidationError("This AI suggestion has already been reviewed.")
    valid = {
        AiSuggestion.Status.ACCEPTED,
        AiSuggestion.Status.EDITED_AND_ACCEPTED,
        AiSuggestion.Status.REJECTED,
    }
    if decision not in valid:
        raise ValidationError("Decision must be accepted, edited_and_accepted, or rejected.")

    note = decision_note.strip()[:300]
    if decision == AiSuggestion.Status.REJECTED and not note:
        raise ValidationError("Provide a decision note when rejecting an AI suggestion.")
    if decision == AiSuggestion.Status.EDITED_AND_ACCEPTED and (
        not isinstance(edited_payload, dict) or not edited_payload
    ):
        raise ValidationError("Provide edited_payload when choosing edited_and_accepted.")

    now = timezone.now()
    suggestion.status = decision
    suggestion.edited_payload = edited_payload if decision == AiSuggestion.Status.EDITED_AND_ACCEPTED else None
    suggestion.decision_note = note
    suggestion.reviewed_by = actor
    suggestion.reviewed_at = now
    suggestion.save(
        update_fields=["status", "edited_payload", "decision_note", "reviewed_by", "reviewed_at", "updated_at"]
    )

    AiAuditLog.objects.create(
        tenant=facility.tenant,
        facility=facility,
        suggestion=suggestion,
        patient=suggestion.patient,
        actor=actor,
        model_version=suggestion.adapter_version,
        prompt_category=suggestion.pilot_type,
        consent_checked=suggestion.patient_id is not None,
        consent_granted=suggestion.patient_id is not None,
        human_decision=decision,
        metadata={"suggestion_id": str(suggestion.pk)},
    )
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action=f"ai.suggestion.{decision}",
        result="success",
        resource_type="ai_suggestion",
        resource_id=suggestion.pk,
        metadata={"pilot_type": suggestion.pilot_type},
    )
    return suggestion
