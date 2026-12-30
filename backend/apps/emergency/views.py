"""Emergency API. Every rule lives in services; reads go through selectors.visible_visits."""
from datetime import timedelta

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Q
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.audit import record_security_event
from apps.core.models import Department, SecurityAuditEvent
from apps.emr.selectors import vitals_for_encounter
from apps.emr.serializers import VitalsInputSerializer, VitalsSerializer
from apps.emr.services import EncounterError
from apps.identity.access import department_for_request, facility_for_request, user_has_permission
from apps.identity.permissions import require_module, require_permission
from apps.identity.selectors import practitioner_for_user
from apps.patients.selectors import authorized_patients
from apps.patients.services import DuplicatePatientError

from . import selectors, serializers as s, services
from .models import AdmissionRequest, EmergencyBed, EmergencyVisit

BOARD_AUDIT_INTERVAL = timedelta(minutes=15)


def _any_of(*codes):
    """The first permission held wins; only a complete refusal is recorded as a denial."""

    class AnyPermission(BasePermission):
        message = "You do not have permission to perform this action."

        def has_permission(self, request, view):
            facility, department = facility_for_request(request), department_for_request(request)
            return any(user_has_permission(request.user, code, facility=facility, department=department)
                       for code in codes[:-1]) or require_permission(codes[-1])().has_permission(request, view)

    return AnyPermission


class EmergencyView(APIView):
    """Subclasses name the permission needed for each method."""

    access: dict = {}

    def get_permissions(self):
        codes = self.access.get(self.request.method) or ("emergency.read",)
        return [require_module("emergency")(), _any_of(*codes)()]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        self.facility = facility_for_request(request)
        if self.facility is None:
            raise PermissionDenied("Select a facility you are authorized to access.")

    def handle_exception(self, exc):
        if isinstance(exc, DuplicatePatientError):
            return Response({"detail": "A patient with this name, sex and date of birth is already registered. "
                                       "Search for them instead."}, status=status.HTTP_409_CONFLICT)
        if isinstance(exc, services.EmergencyConflict):
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        if isinstance(exc, (services.EmergencyError, EncounterError)):
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        if isinstance(exc, DjangoValidationError):
            return Response({"detail": " ".join(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)
        return super().handle_exception(exc)

    def valid(self, serializer_class, data=None):
        payload = serializer_class(data=self.request.data if data is None else data)
        payload.is_valid(raise_exception=True)
        return payload.validated_data

    def visit(self, visit_id):
        visit = selectors.visible_visits(self.request, self.facility).filter(pk=visit_id).first()
        if visit is None:
            raise NotFound("Emergency visit not found.")
        return visit

    def scope(self):
        return {"facility": self.facility, "user": self.request.user, "request": self.request}

    def viewed(self, action, visit=None, **metadata):
        record_security_event(
            request=self.request, actor=self.request.user, facility=self.facility, action=f"emergency.{action}",
            result="success", resource_type="emergency_visit", resource_id=visit.pk if visit else "", metadata=metadata)

    def department(self, department_id):
        return Department.objects.filter(pk=department_id, facility=self.facility, is_active=True).first()

    def visit_response(self, visit_id):
        visit = self.visit(visit_id)
        row = selectors.visit_rows([visit], self.facility)[0]
        practitioner = practitioner_for_user(self.request.user, self.facility)
        return Response(s.VisitDetailSerializer({
            **row, "brought_by": visit.brought_by, "identifying_marks": visit.identifying_marks,
            "is_my_patient": practitioner is not None and practitioner.pk == visit.encounter.practitioner_id,
            "cancel_reason": visit.cancel_reason,
            "triage_history": visit.triage_history.select_related("created_by__staff_profile"),
            "doctor_history": visit.doctor_history.select_related("practitioner__staff"),
            "disposition": getattr(visit, "disposition", None),
            "admission_request": getattr(visit, "admission_request", None),
        }).data)


# ---------------------------------------------------------------- setup

class SettingsView(EmergencyView):
    access = {"GET": ("emergency.configure", "emergency.read"), "PUT": ("emergency.configure",)}

    def current(self):
        row = selectors.settings_for(self.facility)
        return Response(s.EmergencySettingsSerializer({
            "configured": row is not None, "department": row.department if row else None,
            "departments": Department.objects.filter(facility=self.facility, is_active=True, is_clinical=True),
            **{name: getattr(row, name, None) for name in s.TARGET_FIELDS},
        }).data)

    @extend_schema(responses=s.EmergencySettingsSerializer)
    def get(self, request):
        return self.current()

    @extend_schema(request=s.EmergencySettingsInputSerializer, responses=s.EmergencySettingsSerializer)
    def put(self, request):
        data = dict(self.valid(s.EmergencySettingsInputSerializer))
        department = self.department(data.pop("department_id"))
        if department is None:
            raise services.EmergencyError("Choose an active department of this facility.")
        services.save_settings(department=department, targets=data, **self.scope())
        return self.current()


class BedListView(EmergencyView):
    access = {"GET": ("emergency.configure", "emergency.read"), "POST": ("emergency.configure",)}

    @extend_schema(responses=s.BedSerializer(many=True))
    def get(self, request):
        beds = EmergencyBed.objects.filter(facility=self.facility)
        return Response(s.BedSerializer(selectors.beds_with_occupancy(request, self.facility, beds), many=True).data)

    @extend_schema(request=s.BedInputSerializer, responses={201: s.BedSerializer})
    def post(self, request):
        bed = services.save_bed(**self.valid(s.BedInputSerializer), **self.scope())
        row = selectors.beds_with_occupancy(request, self.facility, [bed])[0]
        return Response(s.BedSerializer(row).data, status=status.HTTP_201_CREATED)


class BedView(EmergencyView):
    access = {"PATCH": ("emergency.configure",)}

    @extend_schema(request=s.BedInputSerializer(partial=True), responses=s.BedSerializer)
    def patch(self, request, bed_id):
        if not EmergencyBed.objects.filter(pk=bed_id, facility=self.facility).exists():
            raise NotFound("Bed not found.")
        payload = s.BedInputSerializer(data=request.data, partial=True)
        payload.is_valid(raise_exception=True)
        bed = services.save_bed(bed_id=bed_id, **payload.validated_data, **self.scope())
        return Response(s.BedSerializer(selectors.beds_with_occupancy(request, self.facility, [bed])[0]).data)


# ---------------------------------------------------------------- board and visits

class BoardView(EmergencyView):
    @extend_schema(responses=s.BoardSerializer)
    def get(self, request):
        """Open visits by level, then longest wait. Safe to poll: viewing is audited once
        per user every 15 minutes."""
        data = selectors.board(request, self.facility)
        if not SecurityAuditEvent.objects.filter(
            facility=self.facility, actor=request.user, action="emergency.board.viewed",
            created_at__gte=timezone.now() - BOARD_AUDIT_INTERVAL,
        ).exists():
            self.viewed("board.viewed", count=len(data["visits"]))
        return Response(s.BoardSerializer(data).data)


class VisitListView(EmergencyView):
    access = {"POST": ("emergency.register",)}

    @extend_schema(operation_id="v1_emergency_visits_list", parameters=[s.VisitListQuerySerializer],
                   responses=s.VisitRowSerializer(many=True))
    def get(self, request):
        """The newest 100 visits, optionally by status, visit number, UHID or patient name."""
        query = self.valid(s.VisitListQuerySerializer, request.query_params)
        visits = selectors.visible_visits(request, self.facility)
        if query.get("status"):
            visits = visits.filter(status=query["status"])
        search = query.get("search", "").strip()
        if search:
            visits = visits.filter(Q(encounter__number__iexact=search) | Q(patient__uhid__iexact=search)
                                   | Q(patient__name__icontains=search))
        rows = selectors.visit_rows(visits[:100], self.facility)
        self.viewed("visit.listed", count=len(rows), filters=sorted(name for name, value in query.items() if value))
        return Response(s.VisitRowSerializer(rows, many=True).data)

    @extend_schema(request=s.RegisterVisitSerializer, responses={201: s.RegisteredVisitSerializer})
    def post(self, request):
        data = dict(self.valid(s.RegisterVisitSerializer))
        if "patient_id" in data:
            data["patient"] = authorized_patients(request, self.facility).filter(pk=data.pop("patient_id")).first()
            if data["patient"] is None:
                raise NotFound("Patient not found.")
        elif "new_patient" in data and not user_has_permission(
            request.user, "registration.write", facility=self.facility, department=department_for_request(request)
        ):
            raise PermissionDenied("You cannot create named patient records. Register the patient as unknown, "
                                   "or ask the front office.")
        visit = services.register_arrival(**data, **self.scope())
        return Response(s.RegisteredVisitSerializer(visit).data, status=status.HTTP_201_CREATED)


class VisitView(EmergencyView):
    @extend_schema(responses=s.VisitDetailSerializer)
    def get(self, request, visit_id):
        response = self.visit_response(visit_id)
        self.viewed("visit.viewed", self.visit(visit_id))
        return response


class VisitCancelView(EmergencyView):
    """For whoever may register arrivals, including the front desk, which cannot open visits."""

    access = {"POST": ("emergency.register",)}

    @extend_schema(request=s.ReasonSerializer, responses=s.CancelledVisitSerializer)
    def post(self, request, visit_id):
        if not EmergencyVisit.objects.filter(
                pk=visit_id, facility=self.facility, patient__in=authorized_patients(request, self.facility)).exists():
            raise NotFound("Emergency visit not found.")
        visit = services.cancel_visit(visit_id=visit_id, **self.valid(s.ReasonSerializer), **self.scope())
        return Response(s.CancelledVisitSerializer(visit).data)


class VisitActionView(EmergencyView):
    access = {method: ("emergency.write",) for method in ("POST", "DELETE")}


class TriageView(VisitActionView):
    @extend_schema(request=s.TriageInputSerializer, responses=s.VisitDetailSerializer)
    def post(self, request, visit_id):
        services.triage(visit_id=self.visit(visit_id).pk, **self.valid(s.TriageInputSerializer), **self.scope())
        return self.visit_response(visit_id)


class VitalsView(VisitActionView):
    @extend_schema(responses=VitalsSerializer(many=True))
    def get(self, request, visit_id):
        visit = self.visit(visit_id)
        rows = VitalsSerializer(vitals_for_encounter(visit.encounter_id), many=True).data
        self.viewed("vitals.viewed", visit)
        return Response(rows)

    @extend_schema(request=VitalsInputSerializer, responses={201: VitalsSerializer})
    def post(self, request, visit_id):
        vitals = services.record_vitals(
            visit_id=self.visit(visit_id).pk, values=self.valid(VitalsInputSerializer), **self.scope())
        return Response(VitalsSerializer(vitals).data, status=status.HTTP_201_CREATED)


class DoctorView(VisitActionView):
    @extend_schema(request=s.ReasonSerializer, responses=s.VisitDetailSerializer)
    def post(self, request, visit_id):
        """The signed-in doctor takes the patient (a reason is needed to take over)."""
        services.take_patient(visit_id=self.visit(visit_id).pk, **self.valid(s.ReasonSerializer), **self.scope())
        return self.visit_response(visit_id)


class VisitBedView(VisitActionView):
    @extend_schema(request=s.AssignBedSerializer, responses=s.VisitDetailSerializer)
    def post(self, request, visit_id):
        services.assign_bed(visit_id=self.visit(visit_id).pk, **self.valid(s.AssignBedSerializer), **self.scope())
        return self.visit_response(visit_id)

    @extend_schema(responses=s.VisitDetailSerializer)
    def delete(self, request, visit_id):
        services.release_bed(visit_id=self.visit(visit_id).pk, **self.scope())
        return self.visit_response(visit_id)


class DispositionView(VisitActionView):
    @extend_schema(request=s.DispositionInputSerializer, responses=s.VisitDetailSerializer)
    def post(self, request, visit_id):
        data = dict(self.valid(s.DispositionInputSerializer))
        kind, department_id = data.pop("kind"), data.pop("department_id", None)
        if department_id is not None:
            data["department"] = self.department(department_id)
        services.close_visit(visit_id=self.visit(visit_id).pk, kind=kind, data=data, **self.scope())
        return self.visit_response(visit_id)


class AdmissionRequestListView(EmergencyView):
    @extend_schema(responses=s.AdmissionRequestSerializer(many=True))
    def get(self, request):
        """Admission requests still waiting for IPD to admit the patient."""
        rows = AdmissionRequest.objects.filter(
            status=AdmissionRequest.Status.PENDING, visit__in=selectors.visible_visits(request, self.facility),
        ).select_related("visit__encounter", "visit__patient", "department", "requested_by__staff")
        data = s.AdmissionRequestSerializer(rows, many=True).data
        self.viewed("admission_request.listed", count=len(data))
        return Response(data)


class AdmissionRequestCancelView(VisitActionView):
    @extend_schema(request=s.ReasonSerializer, responses=s.AdmissionRequestSerializer)
    def post(self, request, request_id):
        if not AdmissionRequest.objects.filter(
                pk=request_id, visit__in=selectors.visible_visits(request, self.facility)).exists():
            raise NotFound("Admission request not found.")
        row = services.cancel_admission_request(request_id=request_id, **self.valid(s.ReasonSerializer), **self.scope())
        return Response(s.AdmissionRequestSerializer(row).data)


# ---------------------------------------------------------------- medico-legal

class MedicoLegalView(EmergencyView):
    """Without the medico-legal permission the answer is the same 403 whether or not a case exists."""

    access = {"GET": ("emergency.mlc_read",), "PUT": ("emergency.mlc_write",), "POST": ("emergency.mlc_write",)}

    def get_permissions(self):
        # Every medico-legal answer contains the record, so writing also needs the read permission.
        return [*super().get_permissions(), require_permission("emergency.mlc_read")()]

    def case_response(self, case):
        return Response(s.MedicoLegalCaseEnvelopeSerializer({"case": case}).data)

    @extend_schema(responses=s.MedicoLegalCaseEnvelopeSerializer)
    def get(self, request, visit_id):
        return self.case_response(services.view_case(visit=self.visit(visit_id), **self.scope()))

    @extend_schema(request=s.MedicoLegalInputSerializer, responses=s.MedicoLegalCaseEnvelopeSerializer)
    def put(self, request, visit_id):
        fields = dict(self.valid(s.MedicoLegalInputSerializer))
        return self.case_response(services.save_case(
            visit_id=self.visit(visit_id).pk, expected_version=fields.pop("version"), fields=fields, **self.scope()))


class MedicoLegalLockView(MedicoLegalView):
    http_method_names = ["post", "options"]

    @extend_schema(request=s.ExpectedVersionSerializer, responses=s.MedicoLegalCaseEnvelopeSerializer)
    def post(self, request, visit_id):
        version = self.valid(s.ExpectedVersionSerializer)["version"]
        return self.case_response(services.lock_case(
            visit_id=self.visit(visit_id).pk, expected_version=version, **self.scope()))


class MedicoLegalAddendumView(MedicoLegalView):
    http_method_names = ["post", "options"]

    @extend_schema(request=s.AddendumInputSerializer, responses=s.MedicoLegalCaseEnvelopeSerializer)
    def post(self, request, visit_id):
        return self.case_response(services.add_case_addendum(
            visit_id=self.visit(visit_id).pk, **self.valid(s.AddendumInputSerializer), **self.scope()))
