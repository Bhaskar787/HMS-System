"""Conservative, independently approved patient merges. No clinical FK transfers."""
import hashlib
import json

from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core import crypto
from apps.core.audit import record_security_event
from apps.core.lifecycle import (LifecycleConflict, LifecyclePolicy, CONFIRMATION_LIFETIME,
    issue_lifecycle_confirmation, consume_lifecycle_confirmation)
from apps.core.modules import is_module_enabled
from apps.identity.access import facility_for_request, department_for_request, department_scope_is_valid
from apps.identity.models import RoleAssignment, RolePermission, StaffProfile
from apps.identity.selectors import active_role_assignments
from apps.portal.models import AssistedVerification, OTPChallenge, PatientAccount
from apps.portal.otp import keyed
from apps.scheduling.models import Appointment
from .models import Patient, PatientMerge, PatientMergeRequest
from .selectors import visible_patient_queryset, patients_in_department

REVIEW = "registration.review_duplicates"
MERGE = "registration.merge_patient"
HISTORY = "registration.read_merge_history"


def digest(value):
    return hashlib.sha256(json.dumps(value, cls=DjangoJSONEncoder, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def granted(user, facility, code, department=None):
    # Explicit grants are required even for system superusers.
    groups = active_role_assignments(user).filter(facility=facility)
    groups = groups.filter(Q(department__isnull=True) | Q(department=department)) if department else groups.filter(department__isnull=True)
    return (is_module_enabled(facility, "registration") and
            RolePermission.objects.filter(group_id__in=groups.values("group_id"), permission__code=code).exists())


def scope(request, code, *, wide=False):
    facility = facility_for_request(request)
    if not facility or not department_scope_is_valid(request):
        raise PermissionDenied("Select an authorized facility.")
    department = department_for_request(request)
    staff = StaffProfile.objects.filter(user=request.user, facility=facility, status=StaffProfile.Status.ACTIVE).first()
    grant_department = None if wide else department
    if (not staff or not granted(request.user, facility, code, grant_department)
            or not granted(request.user, facility, "registration.read", grant_department)):
        raise PermissionDenied("Explicit authorization is required.")
    return facility, department


def visible(request, code=REVIEW, wide=False):
    facility, department = scope(request, code, wide=wide)
    qs = visible_patient_queryset(facility)
    if not all(granted(request.user, facility, p) for p in (code, "registration.read")):
        qs = patients_in_department(qs, facility=facility, department=department)
    return qs


def candidates(request, patient_id):
    qs = visible(request)
    source = qs.filter(pk=patient_id).first()
    if not source or source.status != Patient.Status.ACTIVE:
        raise PermissionDenied("Record is unavailable.")
    contacts = source.contacts.values("kind", "value_normalized")
    contact_match = Q(pk__in=[])
    for contact in contacts:
        contact_match |= Q(contacts__kind=contact["kind"], contacts__value_normalized=contact["value_normalized"])
    ids = source.identifiers.values("kind", "issuer", "value_hash")
    id_match = Q(pk__in=[])
    for item in ids:
        id_match |= Q(identifiers__kind=item["kind"], identifiers__issuer=item["issuer"], identifiers__value_hash=item["value_hash"])
    demographic = Q(name_normalized=source.name_normalized, dob=source.dob, sex=source.sex) if source.dob else Q(pk__in=[])
    matches = qs.filter(status=Patient.Status.ACTIVE).exclude(pk=source.pk).filter(
        demographic | contact_match | id_match).distinct().order_by("uhid")[:51]
    return {"source": {"id": str(source.pk), "uhid": source.uhid, "name": source.name},
            "candidates": [{"id": str(p.pk), "uhid": p.uhid, "name": p.name, "dob": p.dob,
                            "sex": p.sex} for p in list(matches)[:50]], "truncated": len(matches) > 50}


def lock_actors_and_patients(request, source_id, canonical_id, requester_id=None):
    # Lifecycle locks the actor too. Use a stable order for opposing merges.
    users = sorted({request.user.pk, *([requester_id] if requester_id else [])})
    locked_users = list(get_user_model().objects.select_for_update().filter(pk__in=users).order_by("pk"))
    assignments = list(RoleAssignment.objects.select_for_update().filter(user_id__in=users).order_by("pk"))
    list(RolePermission.objects.select_for_update().filter(group_id__in={a.group_id for a in assignments},
        permission__code=MERGE).order_by("pk"))
    list(StaffProfile.objects.select_for_update().filter(user_id__in=users).order_by("pk"))
    request.user = next(u for u in locked_users if u.pk == request.user.pk)
    scope(request, MERGE, wide=True)
    rows = list(Patient.objects.select_for_update().filter(pk__in=[source_id, canonical_id]).order_by("pk"))
    if len(rows) != 2:
        raise LifecycleConflict("Select two distinct available patients.")
    by_id = {str(p.pk): p for p in rows}
    return by_id[str(source_id)], by_id[str(canonical_id)]


def inspect_pair(source, canonical, facility):
    blockers, warnings = [], []
    if any(p.registered_facility_id != facility.pk or p.is_restricted or p.status != Patient.Status.ACTIVE
           for p in (source, canonical)):
        raise PermissionDenied("Records are unavailable.")
    if source.pk == canonical.pk or source.merged_records.exists() or canonical.merged_into_id:
        blockers.append("Self merges and merge chains are unavailable.")
    state = {"patients": [], "dependencies": {}}
    for p in (source, canonical):
        state["patients"].append([str(p.pk), p.uhid, p.registered_facility_id, p.name, p.name_local,
            p.sex, p.dob, p.dob_is_estimated, p.category_id, p.status, p.is_restricted, p.merged_into_id, p.updated_at])
    ids = [source.pk, canonical.pk]
    for name, manager in (("contacts", source.contacts.model.objects), ("identifiers", source.identifiers.model.objects),
            ("addresses", source.addresses.model.objects), ("consents", source.consents.model.objects),
            ("corrections", source.correction_history.model.objects), ("relationships", source.relationships.model.objects),
            ("appointments", Appointment.objects),
            ("accounts", PatientAccount.objects), ("recovery", AssistedVerification.objects)):
        rows = list(manager.select_for_update(nowait=True).filter(patient_id__in=ids).order_by("pk").values())
        state["dependencies"][name] = rows
    deps = state["dependencies"]
    from apps.laboratory.models import LabSpecimen, LabOrder
    from apps.laboratory.selectors import unresolved_orders
    from apps.queue.models import WalkInTicket
    deps["laboratory_orders"] = list(LabOrder.objects.filter(pk__in=unresolved_orders(patient_ids=ids))
        .order_by("pk").values("id", "revision", "status"))
    deps["laboratory_specimens"] = list(LabSpecimen.objects.filter(order__patient_id__in=ids)
                                       .order_by("pk").values("id", "order_id", "revision"))
    deps["walk_in_tickets"] = list(WalkInTicket.objects.select_for_update(nowait=True)
        .filter(patient_id__in=ids).order_by("pk").values())
    from apps.emergency.models import AdmissionRequest, EmergencyVisit
    deps["emergency_visits"] = list(EmergencyVisit.objects.select_for_update(nowait=True)
        .filter(patient_id__in=ids).order_by("pk").values("id", "patient_id", "status", "updated_at"))
    deps["admission_requests"] = list(AdmissionRequest.objects.select_for_update(nowait=True)
        .filter(visit__patient_id__in=ids).order_by("pk").values("id", "status", "updated_at"))
    from apps.ipd.selectors import merge_blockers as ipd_merge_blockers, merge_rows as ipd_merge_rows
    deps.update(ipd_merge_rows(ids))
    from apps.billing.selectors import merge_blockers as billing_merge_blockers, merge_rows as billing_merge_rows
    deps.update(billing_merge_rows(ids))
    from apps.ot.selectors import merge_blockers as ot_merge_blockers, merge_rows as ot_merge_rows
    deps.update(ot_merge_rows(ids))
    from apps.claims.selectors import merge_blockers as claims_merge_blockers, merge_rows as claims_merge_rows
    deps.update(claims_merge_rows(ids))
    from apps.radiology.selectors import merge_blockers as rad_merge_blockers, merge_rows as rad_merge_rows
    deps.update(rad_merge_rows(ids))
    from apps.blood_bank.selectors import merge_blockers as bb_merge_blockers, merge_rows as bb_merge_rows
    deps.update(bb_merge_rows(ids))
    from apps.pharmacy.selectors import unresolved_prescriptions
    deps["prescriptions_to_dispense"] = list(unresolved_prescriptions(ids).order_by("pk").values("id", "status"))
    from apps.call_centre.models import Enquiry
    deps["open_enquiries"] = list(Enquiry.objects.select_for_update(nowait=True).filter(
        patient_id__in=ids, status=Enquiry.Status.OPEN).order_by("pk").values("id", "version"))
    from apps.support.selectors import merge_blockers as support_merge_blockers, merge_rows as support_merge_rows
    deps.update(support_merge_rows(ids))
    from apps.portal.models import RecordShareLink
    deps["active_share_links"] = list(RecordShareLink.objects.select_for_update(nowait=True).filter(
        patient_id__in=ids, revoked_at__isnull=True, expires_at__gt=timezone.now()).order_by("pk").values("id", "scope"))
    from apps.platform_ops.selectors import merge_blockers as platform_merge_blockers, merge_rows as platform_merge_rows
    deps.update(platform_merge_rows(ids))
    from .models import PatientLegacyIdMap
    from apps.portal.models import SyntheticPortalProvenance
    deps["legacy"] = list(PatientLegacyIdMap.objects.filter(patient_id__in=ids).order_by("pk").values())
    account_ids = [r["id"] for r in deps["accounts"]]
    deps["provenance"] = list(SyntheticPortalProvenance.objects.filter(account_id__in=account_ids).order_by("pk").values())
    deps["account_users"] = list(get_user_model().objects.filter(pk__in=[r["user_id"] for r in deps["accounts"]])
        .order_by("pk").values("id", "is_active", "session_version"))
    phones = [r["value_normalized"] for r in deps["contacts"] if r["kind"] == "mobile" and r["is_current"]]
    from django.conf import settings
    keys = [keyed("contact", phone) for phone in phones] if settings.PORTAL_OTP_HMAC_KEY else []
    deps["challenges"] = list(OTPChallenge.objects.select_for_update(nowait=True).filter(
        contact_key__in=keys, consumed_at__isnull=True).order_by("pk").values())
    deps["incoming_relationships"] = list(source.relationships.model.objects.select_for_update(nowait=True)
        .filter(related_patient_id__in=ids).order_by("pk").values())
    if any(r["patient_id"] == source.pk for r in deps["accounts"]):
        blockers.append("The source has a portal account requiring separate resolution.")
    if any(r["status"] in Appointment.ACTIVE for r in deps["appointments"]):
        blockers.append("Unresolved appointments or booking holds exist.")
    if any(r["status"] in WalkInTicket.ACTIVE for r in deps["walk_in_tickets"]):
        blockers.append("Unresolved walk-in tickets exist.")
    if deps["laboratory_orders"]:
        blockers.append("Unresolved laboratory orders require separate resolution.")
    if deps["laboratory_specimens"]:
        blockers.append("Collected laboratory specimens require separate resolution.")
    if any(r["status"] == EmergencyVisit.Status.OPEN for r in deps["emergency_visits"]):
        blockers.append("An open emergency visit exists.")
    if any(r["status"] == AdmissionRequest.Status.PENDING for r in deps["admission_requests"]):
        blockers.append("A pending admission request exists.")
    blockers += ipd_merge_blockers(deps) + billing_merge_blockers(deps) + ot_merge_blockers(deps) + claims_merge_blockers(deps) + rad_merge_blockers(deps) + bb_merge_blockers(deps) + support_merge_blockers(deps)
    if deps["prescriptions_to_dispense"]:
        blockers.append("Prescriptions are waiting at the pharmacy. Dispense or close them first.")
    if deps["open_enquiries"]:
        blockers.append("Open call centre enquiries exist. Close them first.")
    if deps["active_share_links"]:
        blockers.append("Active portal record share links exist. Revoke them first.")
    blockers += platform_merge_blockers(deps)
    active_ids = [r for r in deps["identifiers"] if r["is_active"]]
    for a in active_ids:
        for b in active_ids:
            if (a["patient_id"] == source.pk and b["patient_id"] == canonical.pk
                and (a["kind"], a["issuer"]) == (b["kind"], b["issuer"])
                and a["value_hash"] != b["value_hash"]):
                blockers.append("Patient identifiers conflict.")
    if any(getattr(source, f) != getattr(canonical, f) for f in ("name_normalized", "sex", "dob")):
        warnings.append("Demographics differ. The canonical record remains unchanged.")
    state["merges"] = list(PatientMerge.objects.filter(Q(merged_patient_id__in=ids) | Q(survivor_id__in=ids))
                           .order_by("pk").values())
    state["incoming"] = list(Patient.objects.filter(merged_into_id__in=ids).order_by("pk").values("id", "merged_into_id", "status"))
    def display(p):
        return {"id": str(p.pk), "uhid": p.uhid, "name": p.name, "dob": p.dob, "sex": p.sex,
            "contacts": [{"kind": r["kind"], "current": r["is_current"], "masked": "••••" + r["value_normalized"][-4:]}
                         for r in deps["contacts"] if r["patient_id"] == p.pk],
            "identifiers": [{"kind": r["kind"], "last4": r["value_last4"], "active": r["is_active"]}
                            for r in deps["identifiers"] if r["patient_id"] == p.pk]}
    summary = {"source": display(source), "canonical": display(canonical),
        "counts": {key: len(rows) for key, rows in deps.items()},
        "dependencies_by_patient": {str(p.pk): {
            "appointments": {status: sum(r["patient_id"] == p.pk and r["status"] == status for r in deps["appointments"])
                             for status in Appointment.Status.values},
            "consents": [{"kind": r["kind"], "withdrawn": r["withdrawn_at"] is not None}
                         for r in deps["consents"] if r["patient_id"] == p.pk],
            "portal_account": any(r["patient_id"] == p.pk for r in deps["accounts"]),
        } for p in (source, canonical)},
        "warnings": sorted(set(warnings)), "blockers": sorted(set(blockers))}
    return state, summary


def policy(source, canonical, reason, request_id=None):
    def resolve(request, patient):
        facility, _ = scope(request, MERGE, wide=True)
        if patient.registered_facility_id != facility.pk or patient.is_restricted or patient.status != Patient.Status.ACTIVE:
            raise PermissionDenied("Record is unavailable.")
        return facility, None

    def inspect(patient, facility, department):
        state, summary = inspect_pair(patient, canonical, facility)
        return {"state": digest([state, str(canonical.pk), reason, str(request_id)]),
                "dependencies": summary["warnings"], "blockers": summary["blockers"]}
    return LifecyclePolicy(model=Patient, permission="", scope_resolver=resolve, authorize=lambda *args: None,
        inspect_locked=inspect, audit_action="patient.merge.approve" if request_id else "patient.merge.request")


def reauthenticate(request, password):
    if not isinstance(password, str) or not check_password(password, request.user.password):
        raise PermissionDenied("Password reauthentication is required.")


@transaction.atomic
def preview_request(request, source_id, canonical_id, reason):
    facility, _ = scope(request, MERGE, wide=True)
    source, canonical = lock_actors_and_patients(request, source_id, canonical_id)
    _, summary = inspect_pair(source, canonical, facility)
    receipt = issue_lifecycle_confirmation(request, policy=policy(source, canonical, reason), resource_id=source.pk)
    return {**summary, **receipt}


@transaction.atomic
def request_merge(request, source_id, canonical_id, reason, confirmation, password):
    facility, _ = scope(request, MERGE, wide=True)
    source, canonical = lock_actors_and_patients(request, source_id, canonical_id)
    reauthenticate(request, password)
    consume_lifecycle_confirmation(request, policy=policy(source, canonical, reason), resource_id=source.pk, token=confirmation)
    state, summary = inspect_pair(source, canonical, facility)
    if summary["blockers"]:
        raise LifecycleConflict("Resolve merge blockers first.")
    row = PatientMergeRequest.objects.create(source=source, canonical=canonical, requester=request.user,
        facility=facility, reason_encrypted=crypto.encrypt(reason), state_digest=digest(state),
        expires_at=timezone.now() + CONFIRMATION_LIFETIME)
    record_security_event(request=request, actor=request.user, facility=facility, action="patient.merge.requested",
        result="success", resource_type="patient_merge_request", resource_id=row.pk)
    return row


def approval_context(request, request_id):
    facility, _ = scope(request, MERGE, wide=True)
    row = PatientMergeRequest.objects.filter(pk=request_id, facility=facility).first()
    if not row or row.requester_id == request.user.pk:
        raise PermissionDenied("Independent approval is required.")
    source, canonical = lock_actors_and_patients(request, row.source_id, row.canonical_id, row.requester_id)
    requester = get_user_model().objects.get(pk=row.requester_id)
    if not all(granted(requester, facility, p) for p in (MERGE, "registration.read")) or not StaffProfile.objects.filter(user=requester, facility=facility,
        status=StaffProfile.Status.ACTIVE).exists():
        raise PermissionDenied("Requester authorization has changed.")
    if row.expires_at <= timezone.now() or PatientMerge.objects.filter(request=row).exists():
        raise LifecycleConflict("The request expired or was already executed.")
    state, summary = inspect_pair(source, canonical, facility)
    if digest(state) != row.state_digest or summary["blockers"]:
        raise LifecycleConflict("The request changed. Submit a new request.")
    return row, source, canonical, facility, summary


@transaction.atomic
def preview_approval(request, request_id):
    row, source, canonical, _, summary = approval_context(request, request_id)
    receipt = issue_lifecycle_confirmation(request, policy=policy(source, canonical, row.state_digest, row.pk), resource_id=source.pk)
    return {**summary, **receipt, "request_id": str(row.pk), "reason": crypto.decrypt(row.reason_encrypted),
            "requester": row.requester.get_username()}


@transaction.atomic
def approve_merge(request, request_id, confirmation, password):
    row, source, canonical, facility, _ = approval_context(request, request_id)
    reauthenticate(request, password)
    consume_lifecycle_confirmation(request, policy=policy(source, canonical, row.state_digest, row.pk),
                                   resource_id=source.pk, token=confirmation)
    # Revoke source-bound recovery tickets and pending challenges for its contacts.
    # Shared contacts are excluded so unrelated patients' challenges are untouched.
    now = timezone.now()
    phones = source.contacts.filter(kind="mobile", belongs_to="self", is_current=True).values_list("value_normalized", flat=True)
    from .services import normalize_contact
    for phone in phones:
        if not source.contacts.model.objects.filter(kind="mobile", value_normalized=phone, is_current=True).exclude(patient=source).exists():
            key = keyed("contact", phone)
            challenges = list(OTPChallenge.objects.select_for_update(nowait=True).filter(contact_key=key, consumed_at__isnull=True).values_list("pk", flat=True))
            OTPChallenge.objects.filter(pk__in=challenges).update(consumed_at=now, payload="", code_digest="")
    AssistedVerification.objects.filter(patient=source, consumed_at__isnull=True).update(consumed_at=now)
    from .access_services import invalidate_access
    invalidate_access(request=request, facility=facility, patient=source, reason="patient_merged")
    source.status, source.merged_into = Patient.Status.MERGED, canonical
    source.full_clean()
    source.save()
    result = PatientMerge.objects.create(survivor=canonical, merged_patient=source, requested_by=row.requester,
        approved_by=request.user, reason="Independently approved duplicate merge", merged_at=now, request=row,
        snapshot={"request_id": str(row.pk), "state_digest": row.state_digest})
    record_security_event(request=request, actor=request.user, facility=facility, action="patient.merge.executed",
        result="success", resource_type="patient_merge", resource_id=result.pk,
        metadata={"request_id": str(row.pk), "source_id": str(source.pk), "canonical_id": str(canonical.pk)})
    return result
