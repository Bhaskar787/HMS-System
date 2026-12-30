"""Scoped, versioned patient corrections. All mutations pass through this service."""
import hashlib
import json

from django.contrib.auth.hashers import check_password
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core import crypto
from apps.core.audit import record_security_event
from apps.core.lifecycle import LifecycleConflict, LifecyclePolicy, consume_lifecycle_confirmation, issue_lifecycle_confirmation
from apps.identity.access import department_for_request, department_scope_is_valid, facility_for_request, user_has_permission
from apps.identity.models import StaffProfile
from apps.identity.sessions import revoke_user_sessions
from .models import Patient, PatientAddress, PatientContact, PatientCorrectionHistory, PatientIdentifier
from .normalize import normalize_contact
from .selectors import visible_patient_queryset, patients_in_department
from .services import add_identifier, DuplicateIdentifierError, is_identified

SENSITIVE = {"name", "name_local", "sex", "dob", "dob_is_estimated", "contact", "identifier"}
IDENTITY = {"name", "name_local", "sex", "dob", "dob_is_estimated"}
CONTACT = "registration.correct_patient_contact"
IDENTIFIER = "registration.correct_patient_identifier"
CORRECT = "registration.correct_patient"
HISTORY = "registration.read_correction_history"


def _scope(request, patient, fields=(), history=False):
    facility = facility_for_request(request)
    department = department_for_request(request)
    staff = StaffProfile.objects.filter(user=request.user, status=StaffProfile.Status.ACTIVE).first()
    if (not facility or not department_scope_is_valid(request) or not staff
            or staff.facility_id != facility.pk or patient.registered_facility_id != facility.pk
            or not visible_patient_queryset(facility).filter(pk=patient.pk).exists()):
        raise PermissionDenied("Record is unavailable.")
    from apps.core.modules import is_module_enabled
    if not is_module_enabled(facility, "registration"):
        raise PermissionDenied("Registration is unavailable.")
    required = {"registration.read", HISTORY} if history else {"registration.write"}
    if IDENTITY.intersection(fields):
        required.add(CORRECT)
    if "contact" in fields:
        required.add(CONTACT)
    if "identifier" in fields:
        required.add(IDENTIFIER)
    if not all(user_has_permission(request.user, p, facility=facility, department=department) for p in required):
        raise PermissionDenied("Correction authorization is required.")
    wide = all(user_has_permission(request.user, p, facility=facility) for p in required)
    if not wide and not patients_in_department(
        visible_patient_queryset(facility), facility=facility, department=department
    ).filter(pk=patient.pk).exists():
        raise PermissionDenied("Record is unavailable.")
    if "identifier" in fields and not all(user_has_permission(request.user, p, facility=facility) for p in (IDENTIFIER, "registration.write")):
        raise PermissionDenied("Facility-wide identifier authorization is required.")
    if "contact" in fields and not all(user_has_permission(request.user, p, facility=facility) for p in (CONTACT, "registration.write")):
        raise PermissionDenied("Facility-wide contact authorization is required.")
    return facility, department


def _serializable(value):
    if isinstance(value, dict):
        return {k: _serializable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_serializable(v) for v in value]
    if hasattr(value, "_meta"):
        return value.pk
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _hash(value):
    return hashlib.sha256(json.dumps(_serializable(value), sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _policy(changes, reason):
    fields = set(changes)
    def scope(request, patient):
        return _scope(request, patient, fields)
    def inspect(patient, facility, department):
        contacts = list(patient.contacts.select_for_update().order_by("pk").values(
            "id", "kind", "value_normalized", "is_current", "is_primary", "is_verified"))
        identifiers = list(patient.identifiers.select_for_update().order_by("pk").values(
            "id", "kind", "issuer", "value_hash", "is_active"))
        addresses = list(patient.addresses.select_for_update().order_by("pk").values())
        from apps.portal.models import PatientAccount, AssistedVerification
        account = PatientAccount.objects.select_for_update().filter(patient=patient).first()
        grants = list(AssistedVerification.objects.select_for_update().filter(patient=patient)
                      .order_by("pk").values("id", "consumed_at", "expires_at"))
        state = {"updated": patient.updated_at, "patient": patient.pk.__str__(),
                 "identity": [patient.name, patient.name_local, patient.sex, patient.dob,
                              patient.dob_is_estimated, patient.category_id, patient.status, patient.is_restricted],
                 "contacts": contacts, "identifiers": identifiers, "addresses": addresses,
                 "account": None if not account else [account.pk, account.user_id, account.contact_reverification_required, account.phone,
                     account.email, account.is_active, account.is_verified, account.phone_verified_at,
                     account.user.session_version],
                 "grants": [[g["id"], str(g["consumed_at"]), str(g["expires_at"])] for g in grants],
                 "changes": _hash(changes), "reason": _hash(reason)}
        return {"state": _hash(state), "dependencies": [
            "Patient identity and historical appointments remain linked.",
            *(['Contact changes may revoke portal verification and sessions.'] if "contact" in fields else []),
            *(['This unknown patient counts as identified once a real name and a date of birth are recorded.']
              if patient.status == Patient.Status.UNKNOWN and IDENTITY.intersection(fields) else [])],
            "blockers": []}
    return LifecyclePolicy(model=Patient, permission="", scope_resolver=scope,
        authorize=lambda *args: None, inspect_locked=inspect, audit_action="patient.correction")


@transaction.atomic
def preview(request, patient_id, changes, reason):
    result = issue_lifecycle_confirmation(request, policy=_policy(changes, reason), resource_id=patient_id)
    patient = Patient.objects.get(pk=patient_id)
    values = {}
    for field, proposed in changes.items():
        if field in ("contact", "identifier"):
            values[field] = {"previous": "Protected value", "proposed": "Replacement value"}
        elif field == "address":
            values[field] = {"previous": "Current address retained in history", "proposed": "New address"}
        else:
            values[field] = {"previous": _serializable(getattr(patient, field)), "proposed": _serializable(proposed)}
    return {**result, "patient_uhid": patient.uhid, "values": values}


def _contact(patient, data, challenge_ids):
    from apps.portal.models import PatientAccount, OTPChallenge, AssistedVerification
    from apps.portal.patient_otp import phone_conflicts
    old = PatientContact.objects.select_for_update().filter(pk=data["id"], patient=patient, is_current=True).first()
    if not old:
        raise LifecycleConflict("Contact is no longer current.")
    value = data["value"]
    normalized = normalize_contact(old.kind, value)
    if normalized == old.value_normalized:
        raise ValidationError("The contact is unchanged.")
    account = PatientAccount.objects.select_for_update().filter(patient=patient).first()
    if old.kind == "mobile" and old.belongs_to == "self" and phone_conflicts(normalized, patient, account):
        raise LifecycleConflict("Contact requires further identity review.")
    new = PatientContact(patient=patient, kind=old.kind, value=value, belongs_to=old.belongs_to,
                         is_primary=old.is_primary, is_verified=False, is_current=True)
    old_primary = old.is_primary
    old.is_current = False
    old.is_primary = False
    old.is_verified = False
    old.save(update_fields=["is_current", "is_primary", "is_verified"])
    new.value_normalized = normalized
    new.full_clean()
    new.save()
    now = timezone.now()
    if old.kind == "mobile":
        OTPChallenge.objects.filter(pk__in=challenge_ids, consumed_at__isnull=True).update(
            consumed_at=now, payload="", code_digest="")
    AssistedVerification.objects.filter(patient=patient, consumed_at__isnull=True).update(consumed_at=now)
    if account and ((old.kind == "mobile" and account.phone == old.value_normalized)
                    or (old.kind == "email" and account.email == old.value_normalized)):
        account.is_verified = False
        account.phone_verified_at = None
        account.contact_reverification_required = True
        account.save(update_fields=["is_verified", "phone_verified_at", "contact_reverification_required"])
        revoke_user_sessions(account.user_id)
    return {"previous": old.value, "corrected": new.value}


def _identifier(patient, data):
    old = None
    if data.get("id"):
        old = PatientIdentifier.objects.select_for_update().filter(pk=data["id"], patient=patient, is_active=True).first()
        if not old:
            raise LifecycleConflict("Identifier is no longer current.")
        old_value = crypto.decrypt(old.value_encrypted)
        old.is_active = False
        old.save(update_fields=["is_active"])
    else:
        old_value = None
    try:
        new = add_identifier(patient, data["kind"], data["value"], data.get("issuer", ""))
    except (DuplicateIdentifierError, ValueError):
        raise LifecycleConflict("Identifier requires duplicate review.") from None
    return {"previous": old_value, "corrected": crypto.decrypt(new.value_encrypted)}


def _address(patient, data):
    from .serializers import PatientAddressInputSerializer
    serializer = PatientAddressInputSerializer(data=data)
    serializer.is_valid(raise_exception=True)
    values = dict(serializer.validated_data)
    values["is_current"] = True
    old = list(PatientAddress.objects.select_for_update().filter(patient=patient, kind=values["kind"], is_current=True).values())
    PatientAddress.objects.filter(patient=patient, kind=values["kind"], is_current=True).update(is_current=False)
    address = PatientAddress(patient=patient, **values)
    address.full_clean()
    address.save()
    return {"previous": old, "corrected": _serializable(values)}


@transaction.atomic
def apply(request, patient_id, changes, reason, confirmation=None, password=None):
    sensitive = bool(SENSITIVE.intersection(changes))
    challenge_ids = []
    if "contact" in changes:
        # OTP verification locks the challenge before locking the patient. Acquire
        # the same locks first, and retry rather than waiting on an in-flight OTP.
        from apps.portal.models import OTPChallenge
        from apps.portal.otp import keyed
        old = PatientContact.objects.filter(pk=changes["contact"]["id"], patient_id=patient_id,
                                            is_current=True).first()
        candidate = Patient.objects.filter(pk=patient_id).first()
        if not candidate:
            raise PermissionDenied("Record is unavailable.")
        _scope(request, candidate, changes)
        if old and old.kind == "mobile":
            keys = [keyed("contact", old.value_normalized),
                    keyed("contact", normalize_contact(old.kind, changes["contact"]["value"]))]
            challenge_ids = list(OTPChallenge.objects.select_for_update(nowait=True).filter(
                contact_key__in=keys, consumed_at__isnull=True).order_by("pk").values_list("pk", flat=True))
    if sensitive:
        candidate = Patient.objects.filter(pk=patient_id).first()
        if not candidate:
            raise PermissionDenied("Record is unavailable.")
        _scope(request, candidate, changes)
        patient, facility, department = consume_lifecycle_confirmation(
            request, policy=_policy(changes, reason), resource_id=patient_id, token=confirmation)
        if not isinstance(password, str) or not check_password(password, request.user.password):
            raise PermissionDenied("Recent authentication is required.")
    else:
        patient = Patient.objects.select_for_update().get(pk=patient_id)
        facility, department = _scope(request, patient, changes)
    evidence = {}
    for field, value in changes.items():
        if field == "contact":
            evidence[field] = _contact(patient, value, challenge_ids)
        elif field == "identifier":
            evidence[field] = _identifier(patient, value)
        elif field == "address":
            evidence[field] = _address(patient, value)
        else:
            evidence[field] = {"previous": _serializable(getattr(patient, field)), "corrected": _serializable(value)}
            setattr(patient, field, value)
    if patient.status == Patient.Status.UNKNOWN and IDENTITY.intersection(changes) and is_identified(patient):
        from apps.emergency.selectors import died_in_emergency
        patient.status = Patient.Status.DECEASED if died_in_emergency(patient) else Patient.Status.ACTIVE
        evidence["status"] = {"previous": Patient.Status.UNKNOWN, "corrected": patient.status}
    patient.full_clean()
    patient.save()
    version = (patient.correction_history.order_by("-version").values_list("version", flat=True).first() or 0) + 1
    PatientCorrectionHistory.objects.create(patient=patient, actor=request.user, facility=facility,
        department=department, version=version, fields=sorted(changes),
        evidence_encrypted=crypto.encrypt(json.dumps({"reason": reason, "changes": evidence}, default=str)))
    action = ("patient.contact.corrected" if "contact" in changes else "patient.identifier.corrected"
              if "identifier" in changes else "patient.address.updated" if "address" in changes
              else "patient.demographics.corrected")
    record_security_event(request=request, actor=request.user, facility=facility, action=action, result="success",
        resource_type="patient", resource_id=patient.pk, metadata={"fields": sorted(changes), "version": version})
    return patient


def history(request, patient_id):
    patient = Patient.objects.filter(pk=patient_id).first()
    if not patient:
        raise PermissionDenied("Record is unavailable.")
    _scope(request, patient, history=True)
    result = []
    facility = facility_for_request(request)
    rows = patient.correction_history.select_related("actor")
    if not all(user_has_permission(request.user, p, facility=facility) for p in ("registration.read", HISTORY)):
        rows = rows.filter(department=department_for_request(request))
    for row in rows:
        payload = json.loads(crypto.decrypt(row.evidence_encrypted))
        changes = {}
        for field, values in payload["changes"].items():
            # Identity, contacts, identifiers and addresses are always masked in history responses.
            changes[field] = ({"previous": "Recorded", "corrected": "Updated"} if field in SENSITIVE or field in ("address", "name_local")
                              else values)
        result.append({"version": row.version, "fields": row.fields, "changes": changes,
                       "reason": payload["reason"], "actor": row.actor.get_username(),
                       "created_at": row.created_at, "outcome": row.outcome})
    return result
