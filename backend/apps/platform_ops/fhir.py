"""FHIR R4 read & search facade (Slice 4.3)."""
from django.apps import apps as django_apps
from django.db.models import F
from django.utils import timezone

from apps.emr.models import Encounter, Prescription, Vitals
from apps.identity.models import PractitionerProfile, StaffProfile
from apps.ipd.models import MedicationOrder
from apps.laboratory.order_models import LabOrder
from apps.laboratory.report_models import LabReportVersion
from apps.laboratory.result_models import LabObservation, LabResultSet
from apps.patients.models import Patient
from apps.patients.selectors import authorized_patients

FHIR_GENDER = {
    Patient.Sex.MALE: "male",
    Patient.Sex.FEMALE: "female",
    Patient.Sex.OTHER: "other",
    Patient.Sex.UNKNOWN: "unknown",
}

ENCOUNTER_CLASS = {
    Encounter.Type.OPD: {"system": "http://terminology.hl7.org/CodeSystem/v3-ActCode", "code": "AMB", "display": "ambulatory"},
    Encounter.Type.ER: {"system": "http://terminology.hl7.org/CodeSystem/v3-ActCode", "code": "EMER", "display": "emergency"},
    Encounter.Type.IPD: {"system": "http://terminology.hl7.org/CodeSystem/v3-ActCode", "code": "IMP", "display": "inpatient encounter"},
}

ENCOUNTER_STATUS = {
    Encounter.Status.OPEN: "arrived",
    Encounter.Status.IN_CONSULTATION: "in-progress",
    Encounter.Status.COMPLETED: "finished",
    Encounter.Status.CANCELLED: "cancelled",
}

ORDER_STATUS = {
    LabOrder.Status.SUBMITTED: "active",
    LabOrder.Status.IN_PROGRESS: "active",
    LabOrder.Status.CANCELLATION_REQUESTED: "on-hold",
    LabOrder.Status.CANCELLED: "revoked",
}


def operation_outcome(diagnostics: str, *, severity: str = "error", code: str = "processing") -> dict:
    return {
        "resourceType": "OperationOutcome",
        "issue": [
            {
                "severity": severity,
                "code": code,
                "diagnostics": diagnostics,
            }
        ],
    }


def searchset_bundle(resources: list[dict], *, base_url: str = "", extra_meta: dict | None = None) -> dict:
    bundle = {
        "resourceType": "Bundle",
        "type": "searchset",
        "timestamp": timezone.now().isoformat(),
        "total": len(resources),
        "entry": [
            {
                "fullUrl": f"{base_url.rstrip('/')}/{res['resourceType']}/{res['id']}" if base_url else f"{res['resourceType']}/{res['id']}",
                "resource": res,
            }
            for res in resources
        ],
    }
    if extra_meta:
        bundle["meta"] = extra_meta
    return bundle


def capability_statement(facility) -> dict:
    resources = [
        {"type": "Patient", "interaction": [{"code": "read"}, {"code": "search-type"}], "searchParam": [{"name": "identifier", "type": "token"}, {"name": "name", "type": "string"}, {"name": "gender", "type": "token"}]},
        {"type": "Practitioner", "interaction": [{"code": "read"}, {"code": "search-type"}], "searchParam": [{"name": "name", "type": "string"}, {"name": "identifier", "type": "token"}]},
        {"type": "Encounter", "interaction": [{"code": "read"}, {"code": "search-type"}], "searchParam": [{"name": "patient", "type": "reference"}, {"name": "status", "type": "token"}]},
        {"type": "ServiceRequest", "interaction": [{"code": "read"}, {"code": "search-type"}], "searchParam": [{"name": "patient", "type": "reference"}, {"name": "status", "type": "token"}]},
        {"type": "Observation", "interaction": [{"code": "read"}, {"code": "search-type"}], "searchParam": [{"name": "patient", "type": "reference"}, {"name": "category", "type": "token"}]},
        {"type": "DiagnosticReport", "interaction": [{"code": "read"}, {"code": "search-type"}], "searchParam": [{"name": "patient", "type": "reference"}, {"name": "status", "type": "token"}]},
        {"type": "MedicationRequest", "interaction": [{"code": "read"}, {"code": "search-type"}], "searchParam": [{"name": "patient", "type": "reference"}, {"name": "status", "type": "token"}]},
        {"type": "Claim", "interaction": [{"code": "read"}, {"code": "search-type"}], "searchParam": [{"name": "patient", "type": "reference"}]},
    ]
    return {
        "resourceType": "CapabilityStatement",
        "id": f"hms-fhir-r4-{facility.code.lower()}",
        "status": "active",
        "date": timezone.now().date().isoformat(),
        "kind": "instance",
        "software": {"name": "HMS Phase 4 FHIR R4 Facade", "version": "1.0.0"},
        "implementation": {"description": f"Facility {facility.code} ({facility.name})"},
        "fhirVersion": "4.0.1",
        "format": ["json"],
        "rest": [{"mode": "server", "resource": resources}],
    }


def _visible_patients(request, facility):
    return authorized_patients(request, facility, ("registration.read",))


def _patient_id_filter(param: str | None) -> str:
    if not param:
        return ""
    val = param.strip()
    if val.startswith("Patient/"):
        val = val[len("Patient/"):]
    return val


def to_fhir_patient(patient: Patient) -> dict:
    resource = {
        "resourceType": "Patient",
        "id": str(patient.pk),
        "identifier": [
            {
                "use": "official",
                "system": "urn:hms:uhid",
                "value": patient.uhid,
            }
        ],
        "active": patient.status != Patient.Status.MERGED,
        "name": [{"use": "official", "text": patient.name}],
        "gender": FHIR_GENDER.get(patient.sex, "unknown"),
        "managingOrganization": {"display": patient.registered_facility.code},
    }
    if patient.dob:
        resource["birthDate"] = patient.dob.isoformat()
    if patient.status == Patient.Status.DECEASED:
        resource["deceasedBoolean"] = True
    return resource


def to_fhir_practitioner(profile: PractitionerProfile) -> dict:
    return {
        "resourceType": "Practitioner",
        "id": str(profile.pk),
        "identifier": [
            {
                "system": f"urn:hms:council:{profile.council}",
                "value": profile.registration_no,
            },
            {
                "system": "urn:hms:staff-code",
                "value": profile.staff.staff_code,
            },
        ],
        "active": profile.staff.status == StaffProfile.Status.ACTIVE,
        "name": [{"use": "official", "text": profile.staff.full_name}],
        "qualification": [
            {
                "code": {"text": f"{profile.council} {profile.specialty or 'Practitioner'}".strip()},
            }
        ],
    }


def to_fhir_encounter(enc: Encounter) -> dict:
    resource = {
        "resourceType": "Encounter",
        "id": str(enc.pk),
        "identifier": [{"system": "urn:hms:encounter-number", "value": enc.number}],
        "status": ENCOUNTER_STATUS.get(enc.status, "unknown"),
        "class": ENCOUNTER_CLASS.get(enc.encounter_type, ENCOUNTER_CLASS[Encounter.Type.OPD]),
        "subject": {"reference": f"Patient/{enc.patient_id}", "display": enc.patient.uhid},
        "serviceProvider": {"display": enc.facility.code},
        "period": {"start": enc.opened_at.isoformat()},
    }
    if enc.closed_at:
        resource["period"]["end"] = enc.closed_at.isoformat()
    if enc.practitioner_id:
        resource["participant"] = [
            {"individual": {"reference": f"Practitioner/{enc.practitioner_id}"}}
        ]
    return resource


def to_fhir_service_request(order: LabOrder) -> dict:
    items = list(order.items.select_related("test_version__test").all())
    codings = [
        {"system": "urn:hms:lab-test", "code": it.test_version.test.code, "display": it.test_version.name}
        for it in items
    ]
    resource = {
        "resourceType": "ServiceRequest",
        "id": str(order.pk),
        "identifier": [{"system": "urn:hms:lab-accession", "value": order.accession}],
        "status": ORDER_STATUS.get(order.status, "active"),
        "intent": "order",
        "priority": "urgent" if order.priority == LabOrder.Priority.URGENT else "routine",
        "category": [{"coding": [{"system": "http://snomed.info/sct", "code": "108252007", "display": "Laboratory procedure"}]}],
        "code": {"coding": codings, "text": ", ".join(c["display"] for c in codings) or order.accession},
        "subject": {"reference": f"Patient/{order.patient_id}"},
        "authoredOn": order.requested_at.isoformat(),
        "requester": {"reference": f"Practitioner/{order.ordering_practitioner_id}"},
    }
    if order.encounter_id:
        resource["encounter"] = {"reference": f"Encounter/{order.encounter_id}"}
    return resource


def vitals_to_fhir_observations(vitals: Vitals) -> list[dict]:
    """Expand a Vitals set into individual FHIR R4 vital-signs Observations."""
    mappings = [
        ("bp_systolic", "8480-6", "Systolic blood pressure", "mm[Hg]"),
        ("bp_diastolic", "8462-4", "Diastolic blood pressure", "mm[Hg]"),
        ("pulse", "8867-4", "Heart rate", "/min"),
        ("respiratory_rate", "9279-1", "Respiratory rate", "/min"),
        ("temperature_c", "8310-5", "Body temperature", "Cel"),
        ("spo2", "2708-6", "Oxygen saturation", "%"),
        ("weight_kg", "29463-7", "Body weight", "kg"),
        ("height_cm", "8302-2", "Body height", "cm"),
    ]
    out = []
    for field, loinc, display, unit in mappings:
        val = getattr(vitals, field)
        if val is None:
            continue
        out.append({
            "resourceType": "Observation",
            "id": f"vitals-{vitals.pk}-{field}",
            "status": "final",
            "category": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/observation-category", "code": "vital-signs", "display": "Vital Signs"}]}],
            "code": {"coding": [{"system": "http://loinc.org", "code": loinc, "display": display}], "text": display},
            "subject": {"reference": f"Patient/{vitals.encounter.patient_id}"},
            "encounter": {"reference": f"Encounter/{vitals.encounter_id}"},
            "effectiveDateTime": vitals.taken_at.isoformat(),
            "valueQuantity": {"value": float(val), "unit": unit, "system": "http://unitsofmeasure.org"},
        })
    return out


def lab_obs_to_fhir(obs: LabObservation) -> dict:
    order = obs.result_set.ordered_test.order
    resource = {
        "resourceType": "Observation",
        "id": f"lab-{obs.pk}",
        "status": "final",
        "category": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/observation-category", "code": "laboratory", "display": "Laboratory"}]}],
        "code": {
            "coding": [{"system": "urn:hms:lab-param", "code": obs.parameter.code, "display": obs.parameter.name}],
            "text": obs.parameter.name,
        },
        "subject": {"reference": f"Patient/{order.patient_id}"},
        "basedOn": [{"reference": f"ServiceRequest/{order.pk}"}],
        "effectiveDateTime": (obs.result_set.submitted_at or obs.created_at).isoformat(),
    }
    if order.encounter_id:
        resource["encounter"] = {"reference": f"Encounter/{order.encounter_id}"}
    if obs.availability != LabObservation.Availability.OBSERVED:
        resource["dataAbsentReason"] = {"text": obs.unavailable_reason or "unavailable"}
    elif obs.value_type == "decimal" and obs.numeric_value is not None:
        resource["valueQuantity"] = {
            "value": float(obs.numeric_value),
            "unit": obs.unit.symbol if obs.unit_id else "",
        }
    elif obs.value_type == "coded":
        resource["valueString"] = obs.coded_value
    else:
        resource["valueString"] = obs.text_value
    return resource


def to_fhir_diagnostic_report(version: LabReportVersion) -> dict:
    order = version.report.order
    entries = list(version.manifest.select_related("result_set", "ordered_test__test_version"))
    return {
        "resourceType": "DiagnosticReport",
        "id": str(version.pk),
        "identifier": [{"system": "urn:hms:lab-report", "value": f"{version.report.number}-v{version.number}"}],
        "status": "final" if version.sealed_at else "preliminary",
        "category": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/v2-0074", "code": "LAB", "display": "Laboratory"}]}],
        "code": {"text": ", ".join(e.ordered_test.test_version.name for e in entries) or version.report.number},
        "subject": {"reference": f"Patient/{order.patient_id}"},
        "basedOn": [{"reference": f"ServiceRequest/{order.pk}"}],
        "issued": (version.sealed_at or version.created_at).isoformat(),
    }


def rx_to_fhir_medication_request(rx: Prescription) -> dict:
    items = list(rx.items.all())
    first = items[0] if items else None
    text = f"{first.drug_name} {first.strength} {first.dose} {first.frequency}".strip() if first else f"Prescription {rx.pk}"
    return {
        "resourceType": "MedicationRequest",
        "id": f"rx-{rx.pk}",
        "status": "cancelled" if rx.status == Prescription.Status.CANCELLED else "active",
        "intent": "order",
        "medicationCodeableConcept": {"text": text},
        "subject": {"reference": f"Patient/{rx.encounter.patient_id}"},
        "encounter": {"reference": f"Encounter/{rx.encounter_id}"},
        "authoredOn": rx.issued_at.isoformat(),
        "requester": {"reference": f"Practitioner/{rx.prescriber_id}"},
        "dosageInstruction": [
            {"text": f"{it.drug_name} {it.strength} {it.dose} {it.route} {it.frequency} x {it.duration_days}d".strip()}
            for it in items
        ],
    }


def ipd_order_to_fhir_medication_request(order: MedicationOrder) -> dict:
    return {
        "resourceType": "MedicationRequest",
        "id": f"ipdmed-{order.pk}",
        "status": "active" if order.status == MedicationOrder.Status.ACTIVE else "stopped",
        "intent": "order",
        "medicationCodeableConcept": {"text": f"{order.drug_name} {order.strength}".strip()},
        "subject": {"reference": f"Patient/{order.admission.patient_id}"},
        "encounter": {"reference": f"Encounter/{order.admission.encounter_id}"},
        "authoredOn": order.starts_at.isoformat(),
        "requester": {"reference": f"Practitioner/{order.prescriber_id}"},
        "dosageInstruction": [{"text": f"{order.dose} {order.route} ({order.schedule})".strip()}],
    }


def search_resources(request, facility, resource_type: str, params: dict) -> tuple[dict | None, str | None]:
    """Search FHIR resources with strict facility + authorized_patients scoping."""
    visible_patients = _visible_patients(request, facility)
    patient_ref = _patient_id_filter(params.get("patient"))
    limit = min(max(int(params.get("_count") or 50), 1), 100)

    if resource_type == "Patient":
        qs = visible_patients
        if params.get("_id"):
            qs = qs.filter(pk=params["_id"])
        ident = (params.get("identifier") or "").strip()
        if ident:
            qs = qs.filter(uhid__iexact=ident.split("|")[-1])
        name = (params.get("name") or "").strip()
        if name:
            qs = qs.filter(name__icontains=name)
        gender = (params.get("gender") or "").strip().lower()
        if gender:
            reverse_gender = {v: k for k, v in FHIR_GENDER.items()}
            if gender in reverse_gender:
                qs = qs.filter(sex=reverse_gender[gender])
            else:
                qs = qs.none()
        return searchset_bundle([to_fhir_patient(p) for p in qs.select_related("registered_facility")[:limit]]), None

    if resource_type == "Practitioner":
        qs = PractitionerProfile.objects.filter(
            staff__facility=facility, staff__status=StaffProfile.Status.ACTIVE
        ).select_related("staff")
        if params.get("_id"):
            qs = qs.filter(pk=params["_id"])
        if params.get("name"):
            qs = qs.filter(staff__full_name__icontains=params["name"].strip())
        if params.get("identifier"):
            ident = params["identifier"].strip().split("|")[-1]
            qs = qs.filter(registration_no__iexact=ident)
        return searchset_bundle([to_fhir_practitioner(p) for p in qs[:limit]]), None

    if resource_type == "Encounter":
        qs = Encounter.objects.filter(facility=facility, patient__in=visible_patients).select_related("patient", "facility")
        if patient_ref:
            qs = qs.filter(patient_id=patient_ref)
        if params.get("status"):
            reverse_status = {v: k for k, v in ENCOUNTER_STATUS.items()}
            mapped = reverse_status.get(params["status"].strip().lower())
            qs = qs.filter(status=mapped) if mapped else qs.none()
        return searchset_bundle([to_fhir_encounter(e) for e in qs[:limit]]), None

    if resource_type == "ServiceRequest":
        qs = LabOrder.objects.filter(facility=facility, patient__in=visible_patients).prefetch_related("items__test_version__test")
        if patient_ref:
            qs = qs.filter(patient_id=patient_ref)
        return searchset_bundle([to_fhir_service_request(o) for o in qs[:limit]]), None

    if resource_type == "Observation":
        category = (params.get("category") or "").strip().lower()
        results = []
        if category in ("", "vital-signs"):
            vqs = Vitals.objects.filter(
                encounter__facility=facility, encounter__patient__in=visible_patients
            ).select_related("encounter")
            if patient_ref:
                vqs = vqs.filter(encounter__patient_id=patient_ref)
            for v in vqs[:limit]:
                results.extend(vitals_to_fhir_observations(v))
        if category in ("", "laboratory"):
            lqs = LabObservation.objects.filter(
                result_set__ordered_test__order__facility=facility,
                result_set__ordered_test__order__patient__in=visible_patients,
                result_set__state=LabResultSet.State.AUTHORIZED,
                result_set__invalidated_by__isnull=True,
                generation=F("result_set__revision"),
            ).select_related("parameter", "unit", "result_set__ordered_test__order")
            if patient_ref:
                lqs = lqs.filter(result_set__ordered_test__order__patient_id=patient_ref)
            for obs in lqs[:limit]:
                results.append(lab_obs_to_fhir(obs))
        return searchset_bundle(results[:limit]), None

    if resource_type == "DiagnosticReport":
        qs = LabReportVersion.objects.filter(
            report__facility=facility,
            report__order__patient__in=visible_patients,
            invalidated_by__isnull=True,
            sealed_at__isnull=False,
        ).select_related("report__order").prefetch_related("manifest__ordered_test__test_version")
        if patient_ref:
            qs = qs.filter(report__order__patient_id=patient_ref)
        return searchset_bundle([to_fhir_diagnostic_report(v) for v in qs[:limit]]), None

    if resource_type == "MedicationRequest":
        results = []
        rqs = Prescription.objects.filter(
            encounter__facility=facility, encounter__patient__in=visible_patients
        ).select_related("encounter").prefetch_related("items")
        if patient_ref:
            rqs = rqs.filter(encounter__patient_id=patient_ref)
        for rx in rqs[:limit]:
            results.append(rx_to_fhir_medication_request(rx))
        iqs = MedicationOrder.objects.filter(
            facility=facility, admission__patient__in=visible_patients
        ).select_related("admission")
        if patient_ref:
            iqs = iqs.filter(admission__patient_id=patient_ref)
        for ord_row in iqs[:limit]:
            results.append(ipd_order_to_fhir_medication_request(ord_row))
        return searchset_bundle(results[:limit]), None

    if resource_type == "Claim":
        if not django_apps.is_installed("apps.claims"):
            return searchset_bundle(
                [],
                extra_meta={
                    "tag": [{"system": "urn:hms:fhir-note", "code": "claims-module-not-installed", "display": "Claims app is not installed; returning empty bundle."}]
                },
            ), None
        return searchset_bundle([]), None

    return None, f"Unsupported FHIR R4 resource type '{resource_type}'."


def read_resource(request, facility, resource_type: str, resource_id: str) -> dict | None:
    visible_patients = _visible_patients(request, facility)

    if resource_type == "Patient":
        row = visible_patients.select_related("registered_facility").filter(pk=resource_id).first()
        return to_fhir_patient(row) if row else None

    if resource_type == "Practitioner":
        row = PractitionerProfile.objects.filter(
            pk=resource_id, staff__facility=facility, staff__status=StaffProfile.Status.ACTIVE
        ).select_related("staff").first()
        return to_fhir_practitioner(row) if row else None

    if resource_type == "Encounter":
        row = Encounter.objects.filter(
            pk=resource_id, facility=facility, patient__in=visible_patients
        ).select_related("patient", "facility").first()
        return to_fhir_encounter(row) if row else None

    if resource_type == "ServiceRequest":
        row = LabOrder.objects.filter(
            pk=resource_id, facility=facility, patient__in=visible_patients
        ).prefetch_related("items__test_version__test").first()
        return to_fhir_service_request(row) if row else None

    if resource_type == "Observation":
        if resource_id.startswith("vitals-"):
            parts = resource_id.split("-", 2)
            if len(parts) == 3:
                _, vid, field = parts
                v = Vitals.objects.filter(
                    pk=vid, encounter__facility=facility, encounter__patient__in=visible_patients
                ).select_related("encounter").first()
                if v:
                    for item in vitals_to_fhir_observations(v):
                        if item["id"] == resource_id:
                            return item
            return None
        if resource_id.startswith("lab-"):
            lid = resource_id[4:]
            obs = LabObservation.objects.filter(
                pk=lid,
                result_set__ordered_test__order__facility=facility,
                result_set__ordered_test__order__patient__in=visible_patients,
                result_set__state=LabResultSet.State.AUTHORIZED,
                result_set__invalidated_by__isnull=True,
                generation=F("result_set__revision"),
            ).select_related("parameter", "unit", "result_set__ordered_test__order").first()
            return lab_obs_to_fhir(obs) if obs else None
        return None

    if resource_type == "DiagnosticReport":
        row = LabReportVersion.objects.filter(
            pk=resource_id,
            report__facility=facility,
            report__order__patient__in=visible_patients,
            invalidated_by__isnull=True,
            sealed_at__isnull=False,
        ).select_related("report__order").prefetch_related("manifest__ordered_test__test_version").first()
        return to_fhir_diagnostic_report(row) if row else None

    if resource_type == "MedicationRequest":
        if resource_id.startswith("rx-"):
            rx = Prescription.objects.filter(
                pk=resource_id[3:], encounter__facility=facility, encounter__patient__in=visible_patients
            ).select_related("encounter").prefetch_related("items").first()
            return rx_to_fhir_medication_request(rx) if rx else None
        if resource_id.startswith("ipdmed-"):
            ord_row = MedicationOrder.objects.filter(
                pk=resource_id[7:], facility=facility, admission__patient__in=visible_patients
            ).select_related("admission").first()
            return ipd_order_to_fhir_medication_request(ord_row) if ord_row else None
        return None

    if resource_type == "Claim":
        return None

    return None
