"""HTTP for the "pharmacy" module. Everything that shows a patient needs pharmacy.write (or
record_allergy for allergies) and goes through the patient visibility helpers; pharmacy.read
alone shows only stock and rules."""
from functools import wraps

from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from apps.core.audit import record_security_event
from apps.core.modules import is_module_enabled
from apps.emr.models import Prescription
from apps.identity.access import department_for_request, facility_for_request, user_has_permission
from apps.identity.permissions import require_module, require_permission
from apps.patients.selectors import authorized_patients
from apps.patients.uhid import is_valid_uhid

from . import narcotics, safety, selectors, serializers as shapes, services
from .models import DispenseLine, InteractionRule, PaediatricDoseRule, PatientAllergy, SubstanceGroup

RULES = {
    "groups": (SubstanceGroup, shapes.SubstanceGroupSerializer),
    "interactions": (InteractionRule, shapes.InteractionRuleSerializer),
    "dose-limits": (PaediatricDoseRule, shapes.PaediatricDoseRuleSerializer),
}


def access(action, module="pharmacy"):
    return permission_classes([require_module(module), require_permission(f"{module}.{action}")])


def current_facility(request):
    facility = facility_for_request(request)
    if facility is None:
        raise PermissionDenied("Select a facility you are authorized to access.")
    return facility


def may(request, facility, code) -> bool:
    return user_has_permission(request.user, code, facility=facility, department=department_for_request(request))


def readable_errors(view):
    """A broken rule is a 400 with a sentence the user can act on."""
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        try:
            return view(request, *args, **kwargs)
        except ValidationError as exc:
            return Response({"detail": " ".join(exc.messages)}, status=400)
        except services.SafetyAlertsError as exc:
            return Response({"detail": str(exc), **exc.result}, status=409)
    return wrapped


def checked(serializer, data):
    form = serializer(data=data)
    form.is_valid(raise_exception=True)
    return form.validated_data


def scanned_uhid(text) -> str:
    uhid = text.strip().upper()
    if not is_valid_uhid(uhid):
        raise ValidationError("That is not a valid UHID. Scan the QR code again or type it like A01-0000012-3.")
    return uhid


def _patient_by_uhid(request, facility, uhid):
    patient = authorized_patients(request, facility).filter(uhid=scanned_uhid(uhid)).first()
    if patient is None:
        raise Http404
    return patient


def _prescription(request, facility, prescription_id):
    return get_object_or_404(selectors.visible_prescriptions(request, facility), pk=prescription_id)


def _patient_data(patient):
    return {"uhid": patient.uhid, "name": patient.name, "sex": patient.sex, "age_years": safety.age_in_years(patient),
            "dob_is_estimated": patient.dob_is_estimated}


def _summary(prescription):
    items = list(prescription.items.all())
    return {
        "id": prescription.pk, "issued_at": prescription.issued_at.isoformat(), "state": selectors.prescription_state(prescription),
        "patient": _patient_data(prescription.encounter.patient), "prescriber": prescription.prescriber.staff.full_name,
        "medicines": [f"{row.drug_name} {row.strength}".strip() for row in items],
        "has_controlled": any(row.controlled for row in items),
    }


def _detail(prescription):
    totals = selectors.line_totals([prescription.pk])
    patient = prescription.encounter.patient
    allergies = safety.active_allergies(patient)
    fulfilment = getattr(prescription, "fulfilment", None)
    dispenses = prescription.dispenses.select_related("store", "created_by", "witness").prefetch_related(
        "lines__item", "lines__batch", "lines__charge", "lines__returns",
        "lines__returns__replacement_charge", "lines__returns__credit_note", "lines__returns__refund", "overrides")
    return {
        **_summary(prescription), "advice": prescription.advice,
        "cancel_reason": prescription.cancel_reason, "close_reason": fulfilment.close_reason if fulfilment else "",
        "prescriber_registration": f"{prescription.prescriber_council} {prescription.prescriber_registration_no}".strip(),
        "allergies": shapes.AllergySerializer(allergies, many=True).data,
        "checks": {"allergies": safety.allergy_status(allergies), **safety.rule_status(prescription.encounter.facility)},
        "lines": [{
            "id": row.pk, "drug_name": row.drug_name, "strength": row.strength, "form": row.form, "dose": row.dose,
            "route": row.get_route_display(), "frequency": row.get_frequency_display(), "duration_days": row.duration_days,
            "instructions": row.instructions, "controlled": row.controlled, "prescribed": str(row.quantity),
            "valid_until": selectors.valid_until(prescription, row.controlled).isoformat(),
            "expired": selectors.valid_until(prescription, row.controlled) < timezone.localdate(),
            "remaining": f"{selectors.remaining_quantity(row, totals).normalize():f}",
        } for row in prescription.items.all()],
        "dispenses": [{
            "id": str(row.pk), "number": row.number, "store_code": row.store.code, "created_at": row.created_at.isoformat(),
            "dispensed_by": row.created_by.username, "witness": row.witness.username if row.witness else None,
            "safety_checks": row.safety_checks,
            "overrides": [{"kind": o.kind, "message": o.message, "reason": o.reason} for o in row.overrides.all()],
            "lines": [_line_data(line) for line in row.lines.all()],
        } for row in dispenses],
    }


def _line_data(line):
    returns = list(line.returns.all())
    charge = returns[-1].replacement_charge if returns else line.charge
    return {
        "id": str(line.pk), "prescription_item_id": line.prescription_item_id, "item_name": line.item.name,
        "issue_unit": line.item.issue_unit, "is_narcotic": line.item.is_narcotic, "batch_no": line.batch.batch_no,
        "expiry_date": line.batch.expiry_date.isoformat() if line.batch.expiry_date else None,
        "quantity": str(line.quantity), "pack_excess": f"{line.pack_excess.normalize():f}", "returned": str(selectors.returned_quantity(line)),
        "unit_price": str(line.unit_price) if line.unit_price is not None else None,
        "charge_status": charge.status if charge else "cancelled",
        "substitution_reason": line.substitution_reason, "batch_override_reason": line.batch_override_reason,
        "controlled_mismatch_reason": line.controlled_mismatch_reason,
        "returns": [{
            "number": r.number, "quantity": str(r.quantity), "is_resaleable": r.is_resaleable, "reason": r.reason,
            "created_at": r.created_at.isoformat(),
            "credit_note_number": r.credit_note.number if r.credit_note_id else None,
            "credit_note_total": str(r.credit_note.total) if r.credit_note_id else None,
            "refund_amount": str(r.refund.amount) if r.refund_id else None,
            "refund_status": r.refund.status if r.refund_id else None,
        } for r in returns],
    }


# ---------------------------------------------------------------- stock

@extend_schema(responses=OpenApiTypes.OBJECT)
@api_view(["GET"])
@access("read")
def stores(request):
    rows = selectors.pharmacy_stores(current_facility(request))
    return Response([{"id": str(row.pk), "code": row.code, "name": row.name} for row in rows])


@extend_schema(parameters=[shapes.CatalogueQuery], responses=OpenApiTypes.OBJECT)
@api_view(["GET"])
@access("read")
def catalogue(request):
    facility = current_facility(request)
    query = checked(shapes.CatalogueQuery, request.query_params)
    store = get_object_or_404(selectors.pharmacy_stores(facility), pk=query["store_id"])
    return Response(selectors.catalogue(facility, store, query["q"].strip()))


@extend_schema(parameters=[shapes.StoreQuery], responses=OpenApiTypes.OBJECT)
@api_view(["GET"])
@access("read")
def expiry_alerts(request):
    facility = current_facility(request)
    store_id = checked(shapes.StoreQuery, request.query_params).get("store_id")
    store = get_object_or_404(selectors.pharmacy_stores(facility), pk=store_id) if store_id else None
    return Response(selectors.expiry_alerts(facility, store))


# ---------------------------------------------------------------- prescriptions

@extend_schema(operation_id="v1_pharmacy_worklist", parameters=[shapes.WorklistQuery], responses=OpenApiTypes.OBJECT)
@api_view(["GET"])
@access("write")
@readable_errors
def prescriptions(request):
    facility = current_facility(request)
    query = checked(shapes.WorklistQuery, request.query_params)
    uhid = scanned_uhid(query["uhid"]) if query.get("uhid", "").strip() else ""
    rows = selectors.worklist(request, facility, uhid=uhid, state=query["state"], days=query["days"])
    record_security_event(
        request=request, actor=request.user, facility=facility, action="pharmacy.worklist.viewed", result="success",
        resource_type="prescription", resource_id="worklist", metadata={"by": "uhid" if uhid else "recent", "results": len(rows)},
    )
    return Response([_summary(row) for row in rows])


@extend_schema(responses=OpenApiTypes.OBJECT)
@api_view(["GET"])
@access("write")
def prescription_detail(request, prescription_id):
    facility = current_facility(request)
    prescription = _prescription(request, facility, prescription_id)
    record_security_event(
        request=request, actor=request.user, facility=facility, action="pharmacy.prescription.viewed", result="success",
        resource_type="prescription", resource_id=prescription.pk,
    )
    return Response(_detail(prescription))


@extend_schema(request=shapes.DispenseCheckInput, responses=OpenApiTypes.OBJECT)
@api_view(["POST"])
@access("write")
@readable_errors
def prescription_check(request, prescription_id):
    """Safety alerts, batches and prices for a proposed dispense. Changes nothing."""
    facility = current_facility(request)
    prescription = _prescription(request, facility, prescription_id)
    data = checked(shapes.DispenseCheckInput, request.data)
    store = get_object_or_404(selectors.pharmacy_stores(facility), pk=data["store_id"])
    return Response(services.preview(facility=facility, store=store, prescription=prescription, lines=data["lines"]))


@extend_schema(request=shapes.DispenseInput, responses={201: OpenApiTypes.OBJECT, 409: OpenApiTypes.OBJECT})
@api_view(["POST"])
@access("write")
@readable_errors
def prescription_dispense(request, prescription_id):
    facility = current_facility(request)
    _prescription(request, facility, prescription_id)
    data = checked(shapes.DispenseInput, request.data)
    store = get_object_or_404(selectors.pharmacy_stores(facility), pk=data["store_id"])
    witness = narcotics.verify_witness(request, facility, data.get("witness"))
    services.dispense(
        facility=facility, store=store, prescription_id=prescription_id, request_id=data["request_id"], lines=data["lines"],
        overrides=data["overrides"], actor=request.user, witness=witness, request=request,
        can_override=may(request, facility, "pharmacy.override_safety"),
        can_handle_controlled=may(request, facility, "narcotics.write"),
    )
    return Response(_detail(_prescription(request, facility, prescription_id)), status=201)


@extend_schema(request=shapes.ReasonInput, responses=OpenApiTypes.OBJECT)
@api_view(["POST"])
@access("write")
@readable_errors
def prescription_close(request, prescription_id):
    facility = current_facility(request)
    _prescription(request, facility, prescription_id)
    data = checked(shapes.ReasonInput, request.data)
    services.close_prescription(facility=facility, prescription_id=prescription_id, reason=data["reason"],
                                actor=request.user, request=request)
    return Response(_detail(_prescription(request, facility, prescription_id)))


@extend_schema(request=shapes.ReturnInput, responses={201: OpenApiTypes.OBJECT})
@api_view(["POST"])
@access("write")
@readable_errors
def dispense_line_return(request, line_id):
    facility = current_facility(request)
    line = get_object_or_404(DispenseLine.objects.select_related("dispense"), pk=line_id, facility=facility)
    prescription_id = _prescription(request, facility, line.dispense.prescription_id).pk
    data = checked(shapes.ReturnInput, request.data)
    witness = narcotics.verify_witness(request, facility, data.pop("witness", None))
    services.return_line(
        facility=facility, line_id=line.pk, actor=request.user, witness=witness, request=request,
        can_handle_controlled=may(request, facility, "narcotics.write"),
        can_credit=is_module_enabled(facility, "billing"), **data,
    )
    return Response(_detail(_prescription(request, facility, prescription_id)), status=201)


# ---------------------------------------------------------------- allergies

def _allergy_data(patient):
    rows = safety.active_allergies(patient)
    return {"patient": _patient_data(patient), "check": safety.allergy_status(rows),
            "allergies": shapes.AllergySerializer(rows, many=True).data}


@extend_schema(methods=["GET"], parameters=[shapes.UhidQuery], responses=OpenApiTypes.OBJECT)
@extend_schema(methods=["POST"], request=shapes.AllergyInput, responses={201: OpenApiTypes.OBJECT})
@api_view(["GET", "POST"])
@access("record_allergy")
@readable_errors
def allergies(request):
    facility = current_facility(request)
    if request.method == "GET":
        patient = _patient_by_uhid(request, facility, checked(shapes.UhidQuery, request.query_params)["uhid"])
        record_security_event(
            request=request, actor=request.user, facility=facility, action="pharmacy.allergy.viewed", result="success",
            resource_type="patient", resource_id=patient.pk,
        )
        return Response(_allergy_data(patient))
    data = dict(checked(shapes.AllergyInput, request.data))
    patient = _patient_by_uhid(request, facility, data.pop("uhid"))
    services.record_allergy(facility=facility, patient=patient, data=data, actor=request.user, request=request)
    return Response(_allergy_data(patient), status=201)


@extend_schema(request=shapes.ReasonInput, responses=OpenApiTypes.OBJECT)
@api_view(["POST"])
@access("record_allergy")
@readable_errors
def allergy_retire(request, allergy_id):
    facility = current_facility(request)
    row = get_object_or_404(PatientAllergy.objects.select_related("patient"), pk=allergy_id, facility=facility)
    patient = get_object_or_404(authorized_patients(request, facility), pk=row.patient.merged_into_id or row.patient_id)
    services.retire_fact(row, facility=facility, reason=checked(shapes.ReasonInput, request.data)["reason"],
                         actor=request.user, request=request)
    return Response(_allergy_data(patient))


# ---------------------------------------------------------------- safety rules

@extend_schema(responses=OpenApiTypes.OBJECT)
@api_view(["GET"])
@access("read")
def safety_rules(request):
    facility = current_facility(request)
    return Response({
        "checks": safety.rule_status(facility),
        **{kind.replace("-", "_"): serializer(
            model.objects.filter(facility=facility, retired_at__isnull=True).select_related("created_by"), many=True).data
           for kind, (model, serializer) in RULES.items()},
    })


def _rule_kind(kind):
    if kind not in RULES:
        raise Http404
    return RULES[kind]


@extend_schema(request=OpenApiTypes.OBJECT, responses={201: OpenApiTypes.OBJECT})
@api_view(["POST"])
@access("configure_safety")
@readable_errors
def safety_rule_add(request, kind):
    facility = current_facility(request)
    model, serializer = _rule_kind(kind)
    row = services.add_rule(model, facility=facility, data=checked(serializer, request.data), actor=request.user, request=request)
    return Response(serializer(row).data, status=201)


@extend_schema(request=shapes.ReasonInput, responses={204: None})
@api_view(["POST"])
@access("configure_safety")
@readable_errors
def safety_rule_retire(request, kind, rule_id):
    facility = current_facility(request)
    row = get_object_or_404(_rule_kind(kind)[0], pk=rule_id, facility=facility)
    services.retire_fact(row, facility=facility, reason=checked(shapes.ReasonInput, request.data)["reason"],
                         actor=request.user, request=request)
    return Response(status=204)
