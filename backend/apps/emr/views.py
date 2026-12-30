"""EMR API."""

from django.db import transaction
from drf_spectacular.utils import extend_schema
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import BasePermission
from rest_framework.response import Response

from apps.core.audit import record_security_event

from apps.identity.access import (
    department_for_request, department_scope_is_valid, facility_for_request, user_has_permission,
)

from apps.identity.permissions import require_module, require_permission
from apps.identity.selectors import practitioner_for_user

from . import selectors, services
from .authorization import clinical_encounters, lock_mutation_scope, lock_encounter_patient
from .serializers import (
    ClinicalNoteSerializer, DiagnosisCodeQuerySerializer, DiagnosisCodeSerializer, DiagnosisInputSerializer,
    DiagnosisRemoveInputSerializer, DiagnosisSerializer, EncounterListQuerySerializer, EncounterSerializer,
    NoteAddendumInputSerializer, NoteAddendumSerializer, NoteDraftInputSerializer, NoteSignInputSerializer,
    PrescriptionCancelInputSerializer, PrescriptionInputSerializer, PrescriptionSerializer, VitalsInputSerializer,
    VitalsSerializer, HistoryQuerySerializer, HistoryVisitSerializer,
)

# Doctors have emr.write; nurses, front office and others emr.read (rbac_catalog).
CAN_READ = [require_module("emr"), require_permission("emr.read")]
class CanRecordVitals(BasePermission):
    """Doctors (emr.write) record vitals; so do nurses once they hold nursing.write in an
    enabled Nursing module."""

    message = "You do not have permission to record vitals."
    CODES = ("emr.write", "nursing.write")

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated or not user.is_active or not department_scope_is_valid(request):
            return False
        facility, department = facility_for_request(request), department_for_request(request)
        return any(user_has_permission(user, code, facility=facility, department=department) for code in self.CODES)


CAN_RECORD_VITALS = [require_module("emr"), CanRecordVitals]
CAN_WRITE_NOTES = [require_module("emr"), require_permission("emr.write")]          # doctors
DOCTOR_WRITE_ACTIONS = {
    "note", "sign_note", "add_addendum", "prescriptions", "cancel_prescription", "diagnoses", "remove_diagnosis",
}

class DiagnosisCodeViewSet(viewsets.ViewSet):
    """Search the diagnosis code list for the doctor's search box (no patient data, not audited)."""

    permission_classes = CAN_READ

    @extend_schema(parameters=[DiagnosisCodeQuerySerializer], responses=DiagnosisCodeSerializer(many=True))
    def list(self, request):
        query = DiagnosisCodeQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        codes = selectors.search_diagnosis_codes(query.validated_data["q"], system=query.validated_data["system"])
        return Response(DiagnosisCodeSerializer(codes, many=True).data)

class EncounterViewSet(viewsets.ViewSet):
    lookup_value_converter = "int"
    permission_classes = CAN_READ

    def dispatch(self, request, *args, **kwargs):
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            with transaction.atomic():
                return super().dispatch(request, *args, **kwargs)
        return super().dispatch(request, *args, **kwargs)

    def get_permissions(self):
        if self.action == "vitals" and self.request.method == "POST":
            return [permission() for permission in CAN_RECORD_VITALS]
        if self.action in DOCTOR_WRITE_ACTIONS and self.request.method != "GET":
            return [permission() for permission in CAN_WRITE_NOTES]
        return super().get_permissions()

    def _encounter(self, request, pk):
        """(facility, encounter, error Response): the encounter must be visible to the caller."""
        facility, queryset = self._queryset(request)
        if facility is None:
            return None, None, Response({"detail": "Select a valid facility."}, status=status.HTTP_403_FORBIDDEN)
        encounter = queryset.filter(pk=pk).first() if str(pk).isdigit() else None
        if encounter is None:
            return facility, None, Response({"detail": "Encounter not found."}, status=status.HTTP_404_NOT_FOUND)
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            lock_encounter_patient(encounter)
            _, authorized = clinical_encounters(request, "emr.write")
            if not authorized.filter(pk=encounter.pk).exists():
                return facility, None, Response({"detail": "Encounter not found."}, status=status.HTTP_404_NOT_FOUND)
        return facility, encounter, None

    def _doctor(self, request, facility):
        practitioner = practitioner_for_user(request.user, facility)
        if practitioner is None:
            return None, Response({"detail": "Only a doctor with a practitioner profile here can write notes."},
                                  status=status.HTTP_403_FORBIDDEN)
        return practitioner, None

    def _audit(self, request, facility, action_name, encounter, **metadata):
        record_security_event(
            request=request, actor=request.user, facility=facility, action=f"emr.note.{action_name}",
            result="success", resource_type="encounter", resource_id=encounter.pk, metadata=metadata,
        )

    @staticmethod
    def _me(request, facility):
        practitioner = practitioner_for_user(request.user, facility)
        return {"my_practitioner_id": practitioner.pk if practitioner else None}

    def _queryset(self, request):
        permission = "emr.write" if request.method != "GET" else "emr.read"
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            lock_mutation_scope(request)
        return clinical_encounters(request, permission)

    @extend_schema(parameters=[EncounterListQuerySerializer], responses=EncounterSerializer(many=True))
    def list(self, request):
        """Encounters for one appointment, one walk-in ticket, or one patient (newest first)."""
        facility, queryset = self._queryset(request)
        if facility is None:
            return Response({"detail": "Select a valid facility."}, status=status.HTTP_403_FORBIDDEN)
        query = EncounterListQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        filters = query.validated_data
        if "appointment" in filters:
            queryset = queryset.filter(appointment_id=filters["appointment"])
        if "walk_in_ticket" in filters:
            queryset = queryset.filter(walk_in_ticket_id=filters["walk_in_ticket"])
        if "patient" in filters:
            queryset = queryset.filter(patient_id=filters["patient"])
        if "status" in filters:
            queryset = queryset.filter(status=filters["status"])
        rows = list(queryset[:50])
        record_security_event(
            request=request, actor=request.user, facility=facility, action="emr.encounter.listed",
            result="success", resource_type="encounter", resource_id="",
            metadata={"filters": sorted(filters), "count": len(rows)},
        )
        return Response(EncounterSerializer(rows, many=True, context=self._me(request, facility)).data)

    @extend_schema(responses=EncounterSerializer)
    def retrieve(self, request, pk=None):
        """One encounter (every view of clinical data is audited, report section 7)."""
        facility, queryset = self._queryset(request)
        if facility is None:
            return Response({"detail": "Select a valid facility."}, status=status.HTTP_403_FORBIDDEN)
        encounter = queryset.filter(pk=pk).first() if str(pk).isdigit() else None
        if encounter is None:
            return Response({"detail": "Encounter not found."}, status=status.HTTP_404_NOT_FOUND)
        record_security_event(
            request=request, actor=request.user, facility=facility, action="emr.encounter.viewed",
            result="success", resource_type="encounter", resource_id=encounter.pk,
        )
        return Response(EncounterSerializer(encounter, context=self._me(request, facility)).data)

    @extend_schema(methods=["GET"], responses=VitalsSerializer(many=True))
    @extend_schema(methods=["POST"], request=VitalsInputSerializer, responses={201: VitalsSerializer})
    @action(detail=True, methods=["get", "post"], url_path="vitals")
    def vitals(self, request, pk=None):
        """GET: every vitals set of this visit, newest first. POST: record a new set
        (a correction is a new set with "corrects": <id of the wrong set>)."""
        facility, encounter, error = self._encounter(request, pk)
        if error:
            return error

        if request.method == "GET":
            rows = list(selectors.vitals_for_encounter(encounter.pk))
            record_security_event(
                request=request, actor=request.user, facility=facility, action="emr.vitals.viewed",
                result="success", resource_type="encounter", resource_id=encounter.pk,
            )
            return Response(VitalsSerializer(rows, many=True).data)

        data = VitalsInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = dict(data.validated_data)
        try:
            vitals = services.record_vitals(
                encounter.pk, values=values, recorded_by=request.user, taken_at=values.pop("taken_at", None),
                note=values.pop("note", ""), corrects_id=values.pop("corrects", None),
            )
        except services.EncounterError as problem:
            return Response({"detail": str(problem)}, status=status.HTTP_409_CONFLICT)
        record_security_event(
            request=request, actor=request.user, facility=facility, action="emr.vitals.recorded",
            result="success", resource_type="vitals", resource_id=vitals.pk,
            metadata={"encounter_id": encounter.pk, "corrects_id": vitals.corrects_id},
        )
        return Response(VitalsSerializer(vitals).data, status=status.HTTP_201_CREATED)



    @extend_schema(methods=["GET"], responses=ClinicalNoteSerializer)
    @extend_schema(methods=["PUT"], request=NoteDraftInputSerializer, responses=ClinicalNoteSerializer)
    @action(detail=True, methods=["get", "put"], url_path="note")
    def note(self, request, pk=None):
        """GET: the visit's note with addenda (404 when none yet). PUT: create or update the
        draft; send `version` from your last load once the note exists (409 if it changed)."""
        facility, encounter, error = self._encounter(request, pk)
        if error:
            return error
        if request.method == "GET":
            note = selectors.note_for_encounter(encounter.pk)
            if note is None:
                return Response({"detail": "No note yet."}, status=status.HTTP_404_NOT_FOUND)
            self._audit(request, facility, "viewed", encounter)
            return Response(ClinicalNoteSerializer(note).data)

        practitioner, error = self._doctor(request, facility)
        if error:
            return error
        data = NoteDraftInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        fields = dict(data.validated_data)
        version = fields.pop("version", None)
        try:
            note = services.save_note_draft(encounter.pk, practitioner_id=practitioner.pk, fields=fields,
                                            expected_version=version, user=request.user)
        except services.EncounterError as problem:
            return Response({"detail": str(problem)}, status=status.HTTP_409_CONFLICT)
        self._audit(request, facility, "saved", encounter, version=note.version, sections=sorted(fields))
        return Response(ClinicalNoteSerializer(selectors.note_for_encounter(encounter.pk)).data)

    @extend_schema(request=NoteSignInputSerializer, responses=ClinicalNoteSerializer)
    @action(detail=True, methods=["post"], url_path="note/sign")
    def sign_note(self, request, pk=None):
        """Sign the draft. After this it never changes; later additions are addenda."""
        facility, encounter, error = self._encounter(request, pk)
        if error:
            return error
        practitioner, error = self._doctor(request, facility)
        if error:
            return error
        data = NoteSignInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            note = services.sign_note(encounter.pk, practitioner_id=practitioner.pk,
                                      expected_version=data.validated_data["version"], user=request.user)
        except services.EncounterError as problem:
            return Response({"detail": str(problem)}, status=status.HTTP_409_CONFLICT)
        self._audit(request, facility, "signed", encounter, version=note.version)
        return Response(ClinicalNoteSerializer(selectors.note_for_encounter(encounter.pk)).data)

    @extend_schema(request=NoteAddendumInputSerializer, responses={201: NoteAddendumSerializer})
    @action(detail=True, methods=["post"], url_path="note/addenda")
    def add_addendum(self, request, pk=None):
        """Add an append-only addendum to the treating doctor’s signed note."""
        facility, encounter, error = self._encounter(request, pk)
        if error:
            return error
        practitioner, error = self._doctor(request, facility)
        if error:
            return error
        data = NoteAddendumInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            addendum = services.add_addendum(encounter.pk, practitioner_id=practitioner.pk,
                                             text=data.validated_data["text"], user=request.user)
        except services.EncounterError as problem:
            return Response({"detail": str(problem)}, status=status.HTTP_409_CONFLICT)
        self._audit(request, facility, "addendum_added", encounter, addendum_id=addendum.pk)
        return Response(NoteAddendumSerializer(addendum).data, status=status.HTTP_201_CREATED)


    @extend_schema(methods=["GET"], responses=PrescriptionSerializer(many=True))
    @extend_schema(methods=["POST"], request=PrescriptionInputSerializer, responses={201: PrescriptionSerializer})
    @action(detail=True, methods=["get", "post"], url_path="prescriptions")
    def prescriptions(self, request, pk=None):
        """GET: the visit's prescriptions, newest first. POST: issue a prescription with all
        its medicines at once (the visit's doctor, while the visit is open)."""
        facility, encounter, error = self._encounter(request, pk)
        if error:
            return error
        if request.method == "GET":
            rows = list(selectors.prescriptions_for_encounter(encounter.pk))
            record_security_event(
                request=request, actor=request.user, facility=facility, action="emr.prescription.viewed",
                result="success", resource_type="encounter", resource_id=encounter.pk,
            )
            return Response(PrescriptionSerializer(rows, many=True).data)

        practitioner, error = self._doctor(request, facility)
        if error:
            return error
        data = PrescriptionInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            prescription = services.issue_prescription(
                encounter.pk, practitioner_id=practitioner.pk, items=data.validated_data["items"],
                advice=data.validated_data["advice"], user=request.user,
            )
        except services.EncounterError as problem:
            return Response({"detail": str(problem)}, status=status.HTTP_409_CONFLICT)
        record_security_event(
            request=request, actor=request.user, facility=facility, action="emr.prescription.issued",
            result="success", resource_type="prescription", resource_id=prescription.pk,
            metadata={"encounter_id": encounter.pk, "lines": len(data.validated_data["items"]),
                      "controlled": any(item["controlled"] for item in data.validated_data["items"])},
        )
        prescription = selectors.prescriptions_for_encounter(encounter.pk).get(pk=prescription.pk)
        return Response(PrescriptionSerializer(prescription).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=PrescriptionCancelInputSerializer, responses=PrescriptionSerializer)
    @action(detail=True, methods=["post"], url_path=r"prescriptions/<int:prescription_id>/cancel")
    def cancel_prescription(self, request, pk=None, prescription_id=None):
        """Cancel an issued prescription with a reason (only the doctor who issued it)."""
        facility, encounter, error = self._encounter(request, pk)
        if error:
            return error
        practitioner, error = self._doctor(request, facility)
        if error:
            return error
        data = PrescriptionCancelInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            prescription = services.cancel_prescription(
                int(prescription_id), encounter_id=encounter.pk, practitioner_id=practitioner.pk,
                reason=data.validated_data["reason"], user=request.user,
            )
        except services.EncounterError as problem:
            return Response({"detail": str(problem)}, status=status.HTTP_409_CONFLICT)
        record_security_event(
            request=request, actor=request.user, facility=facility, action="emr.prescription.cancelled",
            result="success", resource_type="prescription", resource_id=prescription.pk,
            metadata={"encounter_id": encounter.pk},
        )
        prescription = selectors.prescriptions_for_encounter(encounter.pk).get(pk=prescription.pk)
        return Response(PrescriptionSerializer(prescription).data)



    @extend_schema(methods=["GET"], responses=DiagnosisSerializer(many=True))
    @extend_schema(methods=["POST"], request=DiagnosisInputSerializer, responses={201: DiagnosisSerializer})
    @action(detail=True, methods=["get", "post"], url_path="diagnoses")
    def diagnoses(self, request, pk=None):
        """GET: the visit's diagnoses, primary first (removed ones included). POST: add one,
        by code_id from the code search, by free text, or both."""
        facility, encounter, error = self._encounter(request, pk)
        if error:
            return error
        if request.method == "GET":
            rows = list(selectors.diagnoses_for_encounter(encounter.pk))
            record_security_event(
                request=request, actor=request.user, facility=facility, action="emr.diagnosis.viewed",
                result="success", resource_type="encounter", resource_id=encounter.pk,
            )
            return Response(DiagnosisSerializer(rows, many=True).data)

        practitioner, error = self._doctor(request, facility)
        if error:
            return error
        data = DiagnosisInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            diagnosis = services.add_diagnosis(
                encounter.pk, practitioner_id=practitioner.pk, code_id=data.validated_data.get("code_id"),
                text=data.validated_data["text"], is_primary=data.validated_data["is_primary"], user=request.user,
            )
        except services.EncounterError as problem:
            return Response({"detail": str(problem)}, status=status.HTTP_409_CONFLICT)
        record_security_event(
            request=request, actor=request.user, facility=facility, action="emr.diagnosis.added",
            result="success", resource_type="diagnosis", resource_id=diagnosis.pk,
            metadata={"encounter_id": encounter.pk, "code": diagnosis.code_value, "primary": diagnosis.is_primary},
        )
        return Response(DiagnosisSerializer(diagnosis).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=DiagnosisRemoveInputSerializer, responses=DiagnosisSerializer)
    @action(detail=True, methods=["post"], url_path=r"diagnoses/<int:diagnosis_id>/remove")
    def remove_diagnosis(self, request, pk=None, diagnosis_id=None):
        """Remove a wrong diagnosis with a reason (it stays in the history)."""
        facility, encounter, error = self._encounter(request, pk)
        if error:
            return error
        practitioner, error = self._doctor(request, facility)
        if error:
            return error
        data = DiagnosisRemoveInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            diagnosis = services.remove_diagnosis(
                int(diagnosis_id), encounter_id=encounter.pk, practitioner_id=practitioner.pk,
                reason=data.validated_data["reason"], user=request.user,
            )
        except services.EncounterError as problem:
            return Response({"detail": str(problem)}, status=status.HTTP_409_CONFLICT)
        record_security_event(
            request=request, actor=request.user, facility=facility, action="emr.diagnosis.removed",
            result="success", resource_type="diagnosis", resource_id=diagnosis.pk,
            metadata={"encounter_id": encounter.pk},
        )
        return Response(DiagnosisSerializer(diagnosis).data)


    @extend_schema(parameters=[HistoryQuerySerializer], responses=HistoryVisitSerializer(many=True))
    @action(detail=False, methods=["get"], url_path="history")
    def history(self, request):
        """A patient's past visits here, newest first, summarised (complaint, diagnoses,
        latest vitals, medicines). Next page: ?before=<id of the last row>."""
        facility = facility_for_request(request)
        if facility is None:
            return Response({"detail": "Select a valid facility."}, status=status.HTTP_403_FORBIDDEN)
        query = HistoryQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        _, authorized = clinical_encounters(request)
        visits = selectors.patient_history(
            facility, query.validated_data["patient"], authorized=authorized, before_id=query.validated_data.get("before"),
            limit=query.validated_data["limit"],
        )
        record_security_event(
            request=request, actor=request.user, facility=facility, action="emr.history.viewed",
            result="success", resource_type="patient", resource_id=str(query.validated_data["patient"]),
            metadata={"count": len(visits)},
        )
        return Response(HistoryVisitSerializer(visits, many=True).data)
