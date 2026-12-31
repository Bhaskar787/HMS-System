"""On-site Edge Node & Downtime Pack services (Slice 4.2)."""
import hashlib
import hmac
import json
import re

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.core.audit import record_security_event
from apps.patients.models import Patient
from apps.patients.selectors import visible_patient_queryset

from .models import DowntimeBackEntry, DowntimeSnapshot, EdgeNode, EdgeQueueItem, ZplTemplate

PLACEHOLDER_RE = re.compile(r"\{\{([a-zA-Z0-9_]+)\}\}")


def _canonical_hash(payload) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _sanitize_zpl_value(value) -> str:
    """Strip ZPL command prefixes (^, ~) and control chars so data can never inject ZPL commands."""
    text = "" if value is None else str(value)
    cleaned = []
    for ch in text:
        code = ord(ch)
        if code < 32 or code > 126:
            continue
        if ch in ("^", "~"):
            cleaned.append(" ")
        else:
            cleaned.append(ch)
    return "".join(cleaned).strip()


def register_edge_node(
    *,
    facility,
    code: str,
    name: str,
    key_material: str = "",
    key_fingerprint: str = "",
    software_version: str = "",
    capabilities: list[str] | None = None,
    actor=None,
    request=None,
) -> EdgeNode:
    code_clean = code.strip().upper()
    if not code_clean or not name.strip():
        raise ValidationError("Node code and name are required.")
    fp = key_fingerprint.strip().lower()
    if not fp and key_material:
        fp = hashlib.sha256(key_material.encode("utf-8")).hexdigest()
    if not fp:
        raise ValidationError("Provide either a key fingerprint or key material to fingerprint.")
    node = EdgeNode.objects.create(
        tenant=facility.tenant,
        facility=facility,
        code=code_clean,
        name=name.strip(),
        key_fingerprint=fp[:64],
        software_version=software_version.strip()[:40],
        capabilities=[str(c).strip() for c in (capabilities or []) if str(c).strip()],
    )
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="edge.node.registered",
        result="success",
        resource_type="edge_node",
        resource_id=node.pk,
        metadata={"code": node.code, "capabilities": node.capabilities},
    )
    return node


@transaction.atomic
def record_heartbeat(
    *,
    facility,
    node_code: str,
    software_version: str = "",
    capabilities: list[str] | None = None,
    actor=None,
    request=None,
) -> EdgeNode:
    node = EdgeNode.objects.select_for_update().filter(facility=facility, code=node_code.strip().upper()).first()
    if node is None:
        raise ValidationError("Unknown edge node for this facility.")
    if node.status != EdgeNode.Status.ACTIVE:
        raise ValidationError("Suspended edge nodes cannot send heartbeats.")
    node.last_heartbeat_at = timezone.now()
    fields = ["last_heartbeat_at", "updated_at"]
    if software_version.strip():
        node.software_version = software_version.strip()[:40]
        fields.append("software_version")
    if capabilities is not None:
        node.capabilities = [str(c).strip() for c in capabilities if str(c).strip()]
        fields.append("capabilities")
    node.save(update_fields=fields)
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="edge.node.heartbeat",
        result="success",
        resource_type="edge_node",
        resource_id=node.pk,
        metadata={"code": node.code, "software_version": node.software_version},
    )
    return node


def render_zpl_template(*, facility, template_id, context: dict) -> dict:
    template = ZplTemplate.objects.filter(pk=template_id, facility=facility, is_active=True).first()
    if template is None:
        raise ValidationError("Active ZPL template not found for this facility.")
    if not isinstance(context, dict):
        raise ValidationError("Template context must be a JSON object.")

    safe_context = {
        "facility_code": _sanitize_zpl_value(facility.code),
        "facility_name": _sanitize_zpl_value(facility.name),
    }
    for key, val in context.items():
        if isinstance(key, str) and re.fullmatch(r"[a-zA-Z0-9_]+", key):
            safe_context[key] = _sanitize_zpl_value(val)

    rendered = PLACEHOLDER_RE.sub(lambda m: safe_context.get(m.group(1), ""), template.template_body)
    return {
        "template_id": str(template.pk),
        "code": template.code,
        "kind": template.kind,
        "zpl": rendered,
        "sanitized_keys": sorted(safe_context.keys()),
    }


@transaction.atomic
def ingest_edge_batch(
    *,
    facility,
    node_code: str,
    client_batch_id: str,
    source_type: str = "analyzer",
    payload: dict,
    actor=None,
    request=None,
) -> tuple[EdgeQueueItem, bool]:
    batch_id = client_batch_id.strip()
    if not batch_id:
        raise ValidationError("client_batch_id is required.")
    if not isinstance(payload, dict):
        raise ValidationError("payload must be a JSON object.")

    node = EdgeNode.objects.select_for_update().filter(facility=facility, code=node_code.strip().upper()).first()
    if node is None:
        raise ValidationError("Unknown edge node for this facility.")
    if node.status != EdgeNode.Status.ACTIVE:
        raise ValidationError("Suspended edge nodes cannot ingest batches.")

    payload_hash = _canonical_hash(payload)
    existing = EdgeQueueItem.objects.filter(facility=facility, edge_node=node, client_batch_id=batch_id).first()
    if existing is not None:
        if existing.payload_hash != payload_hash:
            raise ValidationError("This client_batch_id was already used for a different payload.")
        return existing, True

    item_status = EdgeQueueItem.Status.INGESTED
    error_detail = ""
    if source_type == "analyzer":
        obs = payload.get("observations")
        spec_ref = payload.get("specimen_reference")
        if not spec_ref or not isinstance(obs, list) or not obs:
            item_status = EdgeQueueItem.Status.REJECTED
            error_detail = "Analyzer payload requires specimen_reference and non-empty observations."

    now = timezone.now()
    try:
        with transaction.atomic():
            item = EdgeQueueItem.objects.create(
                tenant=facility.tenant,
                facility=facility,
                edge_node=node,
                client_batch_id=batch_id,
                payload_hash=payload_hash,
                source_type=source_type.strip()[:32] or "analyzer",
                payload=payload,
                status=item_status,
                error_detail=error_detail,
                ingested_at=now if item_status == EdgeQueueItem.Status.INGESTED else None,
            )
    except IntegrityError:
        existing = EdgeQueueItem.objects.filter(
            facility=facility, edge_node=node, client_batch_id=batch_id
        ).first()
        if existing is None:
            raise
        if existing.payload_hash != payload_hash:
            raise ValidationError("This client_batch_id was already used for a different payload.")
        return existing, True

    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="edge.queue.ingested" if item_status == EdgeQueueItem.Status.INGESTED else "edge.queue.rejected",
        result="success" if item_status == EdgeQueueItem.Status.INGESTED else "failure",
        resource_type="edge_queue_item",
        resource_id=item.pk,
        metadata={"node": node.code, "batch_id": batch_id, "status": item_status},
    )
    return item, False


@transaction.atomic
def export_downtime_snapshot(*, facility, node_code: str = "", actor=None, request=None) -> DowntimeSnapshot:
    node = None
    if node_code.strip():
        node = EdgeNode.objects.filter(facility=facility, code=node_code.strip().upper()).first()
        if node is None:
            raise ValidationError("Unknown edge node for this facility.")
        if node.status != EdgeNode.Status.ACTIVE:
            raise ValidationError("Suspended edge nodes cannot receive downtime snapshots.")

    visible_patients = visible_patient_queryset(facility)

    from apps.ipd.models import Admission, BedStay, MedicationOrder
    from apps.pharmacy.models import PatientAllergy

    admissions = list(
        Admission.objects.filter(
            facility=facility, status=Admission.Status.ADMITTED, patient__in=visible_patients
        ).select_related("patient", "encounter", "admitting_doctor__staff")
    )
    active_stays = {
        stay.admission_id: stay
        for stay in BedStay.objects.filter(
            admission__in=admissions, ended_at__isnull=True
        ).select_related("bed__room__ward")
    }
    census = []
    admission_patient_ids = set()
    for adm in admissions:
        admission_patient_ids.add(adm.patient_id)
        stay = active_stays.get(adm.pk)
        census.append({
            "admission_id": str(adm.pk),
            "encounter_number": adm.encounter.number,
            "patient_id": str(adm.patient_id),
            "uhid": adm.patient.uhid,
            "patient_name": adm.patient.name,
            "ward": stay.bed.room.ward.name if stay else "",
            "bed": stay.bed.code if stay else "",
            "admitted_at": adm.admitted_at.isoformat(),
        })

    allergies = [
        {
            "patient_id": str(a.patient_id),
            "uhid": a.patient.uhid,
            "none_known": a.none_known,
            "substance": a.substance,
            "severity": a.severity,
        }
        for a in PatientAllergy.objects.filter(
            facility=facility, retired_at__isnull=True, patient__in=visible_patients
        ).select_related("patient")
    ]

    mar_orders = [
        {
            "order_id": str(order.pk),
            "admission_id": str(order.admission_id),
            "patient_id": str(order.admission.patient_id),
            "drug_name": order.drug_name,
            "strength": order.strength,
            "dose": order.dose,
            "route": order.route,
            "schedule": order.schedule,
            "dose_times": order.dose_times,
            "is_high_alert": order.is_high_alert,
        }
        for order in MedicationOrder.objects.filter(
            facility=facility,
            status=MedicationOrder.Status.ACTIVE,
            admission__status=Admission.Status.ADMITTED,
            admission__patient__in=visible_patients,
        ).select_related("admission")
    ]

    generated_at = timezone.now().isoformat()
    payload = {
        "facility_code": facility.code,
        "generated_at": generated_at,
        "ipd_census": census,
        "allergies": allergies,
        "active_mar_orders": mar_orders,
    }
    snapshot_hash = _canonical_hash(payload)
    key = getattr(settings, "FIELD_HASH_KEY", "") or "dev-fallback"
    sig = hmac.new(key.encode("utf-8"), snapshot_hash.encode("utf-8"), hashlib.sha256).hexdigest()
    sig_meta = {
        "algorithm": "HMAC-SHA256",
        "envelope_version": 1,
        "encrypted": False,
        "signature": sig,
        "node_code": node.code if node else None,
    }
    summary = {
        "active_admissions": len(census),
        "allergies": len(allergies),
        "active_mar_orders": len(mar_orders),
        "generated_at": generated_at,
    }
    snap = DowntimeSnapshot.objects.create(
        tenant=facility.tenant,
        facility=facility,
        edge_node=node,
        snapshot_hash=snapshot_hash,
        signature_metadata=sig_meta,
        summary=summary,
        payload=payload,
    )
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="edge.downtime.snapshot_exported",
        result="success",
        resource_type="downtime_snapshot",
        resource_id=snap.pk,
        metadata=summary,
    )
    return snap


def _detect_downtime_conflict(facility, patient, encounter, entry_kind: str, recorded_at) -> tuple[bool, str]:
    if encounter is None:
        return False, ""
    if entry_kind == DowntimeBackEntry.EntryKind.VITALS:
        from apps.emr.models import Vitals

        newer = Vitals.objects.filter(encounter=encounter, taken_at__gte=recorded_at).order_by("-taken_at").first()
        if newer is not None:
            return True, f"Online vitals already recorded at {newer.taken_at.isoformat()}."
    elif entry_kind == DowntimeBackEntry.EntryKind.NOTE:
        from apps.emr.models import ClinicalNote

        note = ClinicalNote.objects.filter(encounter=encounter).first()
        if note is not None:
            return True, f"Online clinical note already exists (status={note.status}, v{note.version})."
    elif entry_kind == DowntimeBackEntry.EntryKind.TRIAGE:
        from apps.emergency.models import EmergencyVisit

        er_visit = EmergencyVisit.objects.filter(facility=facility, patient=patient, encounter=encounter).first()
        if er_visit is not None and er_visit.triaged_at and er_visit.triaged_at >= recorded_at:
            return True, f"Online ER triage already recorded at {er_visit.triaged_at.isoformat()}."
    return False, ""


@transaction.atomic
def submit_downtime_back_entry(
    *,
    facility,
    client_entry_id: str,
    patient_id,
    entry_kind: str,
    recorded_at,
    payload: dict,
    encounter_id=None,
    node_code: str = "",
    actor=None,
    request=None,
) -> tuple[DowntimeBackEntry, bool]:
    entry_key = client_entry_id.strip()
    if not entry_key:
        raise ValidationError("client_entry_id is required.")
    if not isinstance(payload, dict) or not payload:
        raise ValidationError("payload must be a non-empty JSON object.")

    patient = visible_patient_queryset(facility).filter(pk=patient_id).first()
    if patient is None:
        raise ValidationError("Select an active visible patient registered at this facility.")

    node = None
    if node_code.strip():
        node = EdgeNode.objects.filter(facility=facility, code=node_code.strip().upper()).first()
        if node is None or node.status != EdgeNode.Status.ACTIVE:
            raise ValidationError("Active edge node not found for this facility.")

    encounter = None
    if encounter_id is not None:
        from apps.emr.models import Encounter

        encounter = Encounter.objects.filter(pk=encounter_id, facility=facility, patient=patient).first()
        if encounter is None:
            raise ValidationError("Encounter not found for this patient at this facility.")

    existing = DowntimeBackEntry.objects.filter(facility=facility, client_entry_id=entry_key).first()
    if existing is not None:
        if _canonical_hash(existing.payload) != _canonical_hash(payload):
            raise ValidationError("This client_entry_id was already used for a different back-entry.")
        return existing, True

    conflict_detected, conflict_detail = _detect_downtime_conflict(
        facility, patient, encounter, entry_kind, recorded_at
    )
    row = DowntimeBackEntry.objects.create(
        tenant=facility.tenant,
        facility=facility,
        edge_node=node,
        client_entry_id=entry_key,
        patient=patient,
        encounter=encounter,
        entry_kind=entry_kind,
        recorded_at=recorded_at,
        payload=payload,
        status=DowntimeBackEntry.Status.PENDING_REVIEW,
        conflict_detected=conflict_detected,
        conflict_detail=conflict_detail[:300],
    )
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="edge.downtime.back_entry_submitted",
        result="success",
        resource_type="downtime_back_entry",
        resource_id=row.pk,
        metadata={"entry_kind": entry_kind, "conflict_detected": conflict_detected},
    )
    return row, False


@transaction.atomic
def review_downtime_back_entry(
    *,
    facility,
    entry_id,
    decision: str,
    review_note: str = "",
    actor,
    request=None,
) -> DowntimeBackEntry:
    entry = DowntimeBackEntry.objects.select_for_update().filter(pk=entry_id, facility=facility).first()
    if entry is None:
        raise ValidationError("Downtime back-entry not found.")
    if entry.status != DowntimeBackEntry.Status.PENDING_REVIEW:
        raise ValidationError("This downtime back-entry has already been reviewed.")
    if decision not in ("commit", "reject"):
        raise ValidationError("Decision must be 'commit' or 'reject'.")

    note = review_note.strip()[:300]
    now = timezone.now()
    if decision == "reject":
        if not note:
            raise ValidationError("Provide a review note when rejecting a downtime back-entry.")
        entry.status = DowntimeBackEntry.Status.REJECTED
        entry.reviewed_by = actor
        entry.reviewed_at = now
        entry.review_note = note
        entry.save(update_fields=["status", "reviewed_by", "reviewed_at", "review_note", "updated_at"])
        record_security_event(
            request=request,
            actor=actor,
            facility=facility,
            action="edge.downtime.back_entry_rejected",
            result="success",
            resource_type="downtime_back_entry",
            resource_id=entry.pk,
            metadata={"entry_kind": entry.entry_kind},
        )
        return entry

    if entry.conflict_detected and not note:
        raise ValidationError("Provide a review note explaining conflict resolution before committing.")

    committed_ref = f"downtime.{entry.entry_kind}:{entry.pk}"
    if entry.entry_kind == DowntimeBackEntry.EntryKind.VITALS and entry.encounter_id:
        from apps.emr.services import EncounterError, record_vitals

        try:
            vitals = record_vitals(
                entry.encounter_id,
                values=entry.payload,
                recorded_by=actor,
                taken_at=entry.recorded_at,
                note=str(entry.payload.get("note") or "Downtime reconciliation")[:200],
                now=now,
            )
            committed_ref = f"emr.vitals:{vitals.pk}"
        except EncounterError as exc:
            raise ValidationError(str(exc)) from exc

    entry.status = DowntimeBackEntry.Status.COMMITTED
    entry.reviewed_by = actor
    entry.reviewed_at = now
    entry.review_note = note
    entry.committed_record_ref = committed_ref
    entry.save(
        update_fields=[
            "status",
            "reviewed_by",
            "reviewed_at",
            "review_note",
            "committed_record_ref",
            "updated_at",
        ]
    )
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="edge.downtime.back_entry_committed",
        result="success",
        resource_type="downtime_back_entry",
        resource_id=entry.pk,
        metadata={"entry_kind": entry.entry_kind, "committed_ref": committed_ref},
    )
    return entry
