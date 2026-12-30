"""Inpatient API (beds, admissions, discharge). Rules live in services and discharge; reads go
through selectors.visible_admissions."""
from django.db.models import Q
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.exceptions import NotFound
from rest_framework.response import Response

from apps.core.audit import record_security_event
from apps.core.models import Department, SecurityAuditEvent
from apps.emergency.selectors import pending_admission_requests
from apps.emergency.views import BOARD_AUDIT_INTERVAL, EmergencyView, _any_of
from apps.identity.permissions import require_module
from apps.patients.selectors import authorized_patients

from . import discharge, selectors, serializers as s, services
from .models import Admission, Bed, BedClass, ChecklistItem, Ward, WardNote

CREATED = status.HTTP_201_CREATED


class FacilityView(EmergencyView):
    """Subclasses name the permission needed for each method; any one of them is enough."""

    modules: tuple = ("ipd",)
    default_access: tuple = ("ipd.read",)

    def codes(self):
        return self.access.get(self.request.method) or self.default_access

    def get_permissions(self):
        return [*(require_module(module)() for module in self.modules), _any_of(*self.codes())()]

    def handle_exception(self, exc):
        if isinstance(exc, services.IpdConflict):
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        if isinstance(exc, services.IpdError):
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return super().handle_exception(exc)

    def admissions(self):
        return selectors.visible_admissions(self.request, self.facility, self.codes())

    def admission(self, admission_id):
        row = self.admissions().filter(pk=admission_id).first()
        if row is None:
            raise NotFound("Admission not found.")
        return row

    def patient(self, patient_id):
        patient = authorized_patients(self.request, self.facility).filter(pk=patient_id).first()
        if patient is None:
            raise NotFound("Patient not found.")
        return patient

    def viewed(self, action, resource=None, *, kind="admission", **metadata):
        record_security_event(
            request=self.request, actor=self.request.user, facility=self.facility, action=action, result="success",
            resource_type=kind, resource_id=resource.pk if resource else "", metadata=metadata)

    def viewed_poll(self, action, **metadata):
        """For screens that reload themselves: one audit row per user every 15 minutes."""
        if not SecurityAuditEvent.objects.filter(
                facility=self.facility, actor=self.request.user, action=action,
                created_at__gte=timezone.now() - BOARD_AUDIT_INTERVAL).exists():
            self.viewed(action, **metadata)


# ---------------------------------------------------------------- setup

class SetupView(FacilityView):
    access = {"GET": ("ipd.configure", "ipd.read", "ipd.admit"), "PUT": ("ipd.configure",)}

    def current(self):
        facility = self.facility
        return Response(s.SetupSerializer({
            "charge_rule": selectors.charge_rule(facility), "bed_classes": BedClass.objects.filter(facility=facility),
            "wards": Ward.objects.filter(facility=facility).prefetch_related("rooms"),
            "checklist": ChecklistItem.objects.filter(facility=facility),
        }).data)

    @extend_schema(responses=s.SetupSerializer)
    def get(self, request):
        return self.current()

    @extend_schema(request=s.ChargeRuleSerializer, responses=s.SetupSerializer)
    def put(self, request):
        """Choose how bed time is charged. Applies to admissions from now on."""
        services.save_charge_rule(**self.valid(s.ChargeRuleSerializer), **self.scope())
        return self.current()


class PlaceListView(FacilityView):
    """Add one ward, room, bed class, bed or checklist line."""

    access = {"POST": ("ipd.configure",)}
    http_method_names = ["post", "options"]
    kind = ""
    serializer = None

    def add(self):
        row = services.save_place(kind=self.kind, **self.valid(self.serializer), **self.scope())
        return Response(self.serializer(row).data, status=CREATED)


class PlaceView(FacilityView):
    access = {"PATCH": ("ipd.configure",)}
    http_method_names = ["patch", "options"]
    kind = ""
    serializer = None

    def change(self, pk):
        if not services.PLACES[self.kind].objects.filter(pk=pk, facility=self.facility).exists():
            raise NotFound("Not found.")
        payload = self.serializer(data=self.request.data, partial=True)
        payload.is_valid(raise_exception=True)
        return Response(self.serializer(services.save_place(
            kind=self.kind, pk=pk, **payload.validated_data, **self.scope())).data)


class WardListView(PlaceListView):
    kind, serializer = "ward", s.WardSerializer

    @extend_schema(request=s.WardSerializer, responses={201: s.WardSerializer})
    def post(self, request):
        return self.add()


class WardView(PlaceView):
    kind, serializer = "ward", s.WardSerializer

    @extend_schema(request=s.WardSerializer(partial=True), responses=s.WardSerializer)
    def patch(self, request, pk):
        return self.change(pk)


class RoomListView(PlaceListView):
    kind, serializer = "room", s.RoomSerializer

    @extend_schema(request=s.RoomSerializer, responses={201: s.RoomSerializer})
    def post(self, request):
        return self.add()


class RoomView(PlaceView):
    kind, serializer = "room", s.RoomSerializer

    @extend_schema(request=s.RoomSerializer(partial=True), responses=s.RoomSerializer)
    def patch(self, request, pk):
        return self.change(pk)


class BedClassListView(PlaceListView):
    kind, serializer = "bed_class", s.BedClassSerializer

    @extend_schema(request=s.BedClassSerializer, responses={201: s.BedClassSerializer})
    def post(self, request):
        return self.add()


class BedClassView(PlaceView):
    kind, serializer = "bed_class", s.BedClassChangeSerializer

    @extend_schema(request=s.BedClassChangeSerializer(partial=True), responses=s.BedClassChangeSerializer)
    def patch(self, request, pk):
        return self.change(pk)


class BedListView(PlaceListView):
    kind, serializer = "bed", s.WardBedSerializer

    @extend_schema(request=s.WardBedSerializer, responses={201: s.WardBedSerializer})
    def post(self, request):
        return self.add()


class BedView(PlaceView):
    kind, serializer = "bed", s.WardBedSerializer

    @extend_schema(request=s.WardBedSerializer(partial=True), responses=s.WardBedSerializer)
    def patch(self, request, pk):
        return self.change(pk)


class ChecklistItemListView(PlaceListView):
    kind, serializer = "checklist_item", s.ChecklistItemSerializer

    @extend_schema(request=s.ChecklistItemSerializer, responses={201: s.ChecklistItemSerializer})
    def post(self, request):
        return self.add()


class ChecklistItemView(PlaceView):
    kind, serializer = "checklist_item", s.ChecklistItemSerializer

    @extend_schema(request=s.ChecklistItemSerializer(partial=True), responses=s.ChecklistItemSerializer)
    def patch(self, request, pk):
        return self.change(pk)


# ---------------------------------------------------------------- bed board

class BoardView(FacilityView):
    access = {"GET": ("ipd.read", "ipd.admit", "ipd.configure")}

    @extend_schema(responses=s.BoardBedSerializer(many=True))
    def get(self, request):
        rows = selectors.board(request, self.facility)
        self.viewed_poll("ipd.board.viewed", kind="bed", count=len(rows))
        return Response(s.BoardBedSerializer(rows, many=True).data)


class OneBedView(FacilityView):
    def bed(self, bed_id):
        if not Bed.objects.filter(pk=bed_id, facility=self.facility).exists():
            raise NotFound("Bed not found.")
        return bed_id


class BedStateView(OneBedView):
    access = {"POST": ("ipd.write", "ipd.configure")}

    @extend_schema(request=s.BedActionSerializer, responses=s.BedStatusSerializer)
    def post(self, request, bed_id):
        """Block a free bed with a reason, unblock it, or mark a vacated bed as cleaned."""
        data = self.valid(s.BedActionSerializer)
        if data["action"] == "block":
            bed = services.block_bed(bed_id=self.bed(bed_id), reason=data["reason"], **self.scope())
        else:
            expected = Bed.Status.VACATED if data["action"] == "cleaned" else Bed.Status.BLOCKED
            bed = services.free_bed(bed_id=self.bed(bed_id), expected=expected, **self.scope())
        return Response(s.BedStatusSerializer(bed).data)


class BedReservationView(OneBedView):
    access = {method: ("ipd.write", "ipd.admit") for method in ("POST", "DELETE")}

    @extend_schema(request=s.ReserveSerializer, responses=s.BedStatusSerializer)
    def post(self, request, bed_id):
        data = self.valid(s.ReserveSerializer)
        reservation = services.reserve_bed(
            bed_id=self.bed(bed_id), patient=self.patient(data["patient_id"]), note=data["note"], **self.scope())
        return Response(s.BedStatusSerializer(reservation.bed).data)

    @extend_schema(responses=s.BedStatusSerializer)
    def delete(self, request, bed_id):
        return Response(s.BedStatusSerializer(services.release_bed(bed_id=self.bed(bed_id), **self.scope())).data)


class BedHistoryView(OneBedView):
    @extend_schema(responses=s.BedEventSerializer(many=True))
    def get(self, request, bed_id):
        """The newest 100 changes. Patients are not named."""
        events = Bed.objects.get(pk=self.bed(bed_id)).events.select_related("created_by__staff_profile")[:100]
        return Response(s.BedEventSerializer(events, many=True).data)


# ---------------------------------------------------------------- admission

class WaitingRequestsView(FacilityView):
    access = {"GET": ("ipd.admit",)}

    @extend_schema(responses=s.WaitingRequestSerializer(many=True))
    def get(self, request):
        """Emergency patients waiting for a bed."""
        rows = s.WaitingRequestSerializer(pending_admission_requests(
            self.facility, authorized_patients(request, self.facility)), many=True).data
        self.viewed("ipd.admission_request.listed", kind="admission_request", count=len(rows))
        return Response(rows)


class AdmitOptionsView(FacilityView):
    access = {"GET": ("ipd.admit",)}

    @extend_schema(responses=s.AdmitOptionsSerializer)
    def get(self, request, patient_id):
        patient = self.patient(patient_id)
        self.viewed("ipd.admit_options.viewed", patient, kind="patient")
        return Response(s.AdmitOptionsSerializer({
            "ready": selectors.charge_rule(self.facility) is not None, "doctors": selectors.doctors(self.facility),
            "departments": Department.objects.filter(facility=self.facility, is_active=True, is_clinical=True),
            **selectors.admission_sources(self.facility, patient),
        }).data)


class AdmissionListView(FacilityView):
    access = {"GET": ("ipd.read", "ipd.admit"), "POST": ("ipd.admit",)}

    @extend_schema(operation_id="v1_ipd_admissions_list", parameters=[s.AdmissionListQuerySerializer],
                   responses=s.AdmissionRowSerializer(many=True))
    def get(self, request):
        """The newest 200 admissions, optionally by status, IP number, UHID or patient name."""
        query = self.valid(s.AdmissionListQuerySerializer, request.query_params)
        admissions = self.admissions()
        if query.get("status"):
            admissions = admissions.filter(status=query["status"])
        search = query.get("search", "").strip()
        if search:
            admissions = admissions.filter(Q(encounter__number__iexact=search) | Q(patient__uhid__iexact=search)
                                           | Q(patient__name__icontains=search))
        rows = selectors.admission_rows(admissions[:200])
        self.viewed("ipd.admission.listed", count=len(rows), filters=sorted(name for name, value in query.items() if value))
        return Response(s.AdmissionRowSerializer(rows, many=True).data)

    @extend_schema(request=s.AdmitSerializer, responses={201: s.AdmittedSerializer})
    def post(self, request):
        data = dict(self.valid(s.AdmitSerializer))
        admission = services.admit(
            patient=self.patient(data.pop("patient_id")), department=self.department(data.pop("department_id")),
            doctor=selectors.doctors(self.facility).filter(pk=data.pop("doctor_id")).first(), **data, **self.scope())
        return Response(s.AdmittedSerializer(admission).data, status=CREATED)


class AdmissionDetailBase(FacilityView):
    def detail(self, admission_id):
        row = selectors.visible_admissions(self.request, self.facility).select_related("charge_rule").filter(
            pk=admission_id).first()
        if row is None:
            raise NotFound("Admission not found.")
        summary = getattr(row, "summary", None)
        return Response(s.AdmissionDetailSerializer({
            **selectors.admission_rows([row])[0], "diagnosis": row.diagnosis, "cancel_reason": row.cancel_reason,
            "is_my_patient": selectors.is_treating_doctor(self.request.user, row), "bed_time_unit": row.charge_rule.unit,
            "bed_time": [] if row.status == Admission.Status.CANCELLED else [
                {"bed_class": bed_class.name, "quantity": quantity}
                for bed_class, quantity in selectors.bed_time(row, row.closed_at or timezone.now())],
            "bed_history": row.bed_stays.select_related("bed__room__ward", "bed_class"),
            "doctor_history": row.doctor_history.select_related("practitioner__staff"),
            "discharge": getattr(row, "discharge", None), "clearance": getattr(row, "clearance", None),
            "gate_pass": getattr(row, "gate_pass", None),
            "summary_status": "none" if summary is None else "signed" if summary.signed_at else "draft",
        }).data)


class AdmissionView(AdmissionDetailBase):
    @extend_schema(responses=s.AdmissionDetailSerializer)
    def get(self, request, admission_id):
        response = self.detail(admission_id)
        self.viewed("ipd.admission.viewed", self.admission(admission_id))
        return response


class AdmissionActionView(AdmissionDetailBase):
    access = {"POST": ("ipd.write",)}


class TransferView(AdmissionActionView):
    @extend_schema(request=s.TransferSerializer, responses=s.AdmissionDetailSerializer)
    def post(self, request, admission_id):
        services.transfer(admission_id=self.admission(admission_id).pk, **self.valid(s.TransferSerializer), **self.scope())
        return self.detail(admission_id)


class TakeOverView(AdmissionActionView):
    @extend_schema(request=s.ReasonSerializer, responses=s.AdmissionDetailSerializer)
    def post(self, request, admission_id):
        """The signed-in doctor becomes the treating doctor (a reason is needed)."""
        services.take_over(admission_id=self.admission(admission_id).pk, **self.valid(s.ReasonSerializer), **self.scope())
        return self.detail(admission_id)


class DischargeView(AdmissionActionView):
    @extend_schema(request=s.DischargeInputSerializer, responses=s.AdmissionDetailSerializer)
    def post(self, request, admission_id):
        data = dict(self.valid(s.DischargeInputSerializer))
        discharge.discharge(admission_id=self.admission(admission_id).pk, kind=data.pop("kind"), data=data, **self.scope())
        return self.detail(admission_id)


class CancelAdmissionView(FacilityView):
    access = {"POST": ("ipd.admit",)}

    @extend_schema(request=s.ReasonSerializer, responses=s.AdmittedSerializer)
    def post(self, request, admission_id):
        """Undo an admission registered by mistake, before any care is recorded."""
        row = services.cancel_admission(
            admission_id=self.admission(admission_id).pk, **self.valid(s.ReasonSerializer), **self.scope())
        return Response(s.AdmittedSerializer(row).data)


class ParticularsView(FacilityView):
    access = {"GET": ("ipd.read", "ipd.admit"), "POST": ("ipd.admit",)}

    @extend_schema(responses=s.ParticularsSerializer(many=True))
    def get(self, request, admission_id):
        """Attendant, consent and estimate: every version, newest first."""
        admission = self.admission(admission_id)
        self.viewed("ipd.particulars.viewed", admission)
        return Response(s.ParticularsSerializer(
            admission.particulars.select_related("created_by__staff_profile"), many=True).data)

    @extend_schema(request=s.ParticularsSerializer, responses={201: s.ParticularsSerializer})
    def post(self, request, admission_id):
        row = services.save_particulars(
            admission_id=self.admission(admission_id).pk, fields=self.valid(s.ParticularsSerializer), **self.scope())
        return Response(s.ParticularsSerializer(row).data, status=CREATED)


class NotesView(FacilityView):
    """Shared by round notes and nursing notes."""

    kind = ""
    input_serializer = None

    def notes(self, admission_id):
        admission = self.admission(admission_id)
        self.viewed(f"ipd.{self.kind}_notes.viewed", admission)
        return Response(s.NoteSerializer(admission.notes.filter(kind=self.kind).select_related(
            "created_by__staff_profile", "correction"), many=True).data)

    def add(self, admission_id):
        note = services.add_note(admission_id=self.admission(admission_id).pk, kind=self.kind,
                                 **self.valid(self.input_serializer), **self.scope())
        return Response(s.NoteSerializer(note).data, status=CREATED)


class RoundsView(NotesView):
    access = {"POST": ("ipd.write",)}
    kind, input_serializer = WardNote.Kind.ROUND, s.RoundNoteInputSerializer

    @extend_schema(responses=s.NoteSerializer(many=True))
    def get(self, request, admission_id):
        return self.notes(admission_id)

    @extend_schema(request=s.RoundNoteInputSerializer, responses={201: s.NoteSerializer})
    def post(self, request, admission_id):
        return self.add(admission_id)


# ---------------------------------------------------------------- leaving

class ChecklistView(FacilityView):
    access = {"POST": ("ipd.write",)}

    def rows(self, admission):
        return Response(s.ChecklistRowSerializer(selectors.checklist_state(admission), many=True).data)

    @extend_schema(responses=s.ChecklistRowSerializer(many=True))
    def get(self, request, admission_id):
        return self.rows(self.admission(admission_id))

    @extend_schema(request=s.TickSerializer, responses=s.ChecklistRowSerializer(many=True))
    def post(self, request, admission_id):
        return self.rows(discharge.tick_checklist(
            admission_id=self.admission(admission_id).pk, **self.valid(s.TickSerializer), **self.scope()))


class SummaryView(FacilityView):
    access = {method: ("ipd.write",) for method in ("PUT", "POST")}

    def answer(self, admission):
        row = Admission.objects.select_related("encounter", "facility").get(pk=admission.pk)
        summary = getattr(row, "summary", None)
        signed = summary is not None and summary.signed_at is not None
        mine = row.status != Admission.Status.CANCELLED and selectors.is_treating_doctor(self.request.user, row)
        assembled = selectors.assemble_summary(row) if mine and not signed else None
        return Response(s.SummarySerializer({
            "version": summary.version if summary else 0, "signed_at": summary.signed_at if summary else None,
            "signed_by_name": summary.signed_by.staff.full_name if signed else "", "can_write": mine, "assembled": assembled,
            "sections": summary.versions.first() if summary and (signed or mine) else assembled,
            "addenda": summary.addenda.select_related("created_by__staff_profile") if signed else [],
        }).data)

    @extend_schema(responses=s.SummarySerializer)
    def get(self, request, admission_id):
        admission = self.admission(admission_id)
        self.viewed("ipd.summary.viewed", admission)
        return self.answer(admission)

    @extend_schema(request=s.SummaryInputSerializer, responses=s.SummarySerializer)
    def put(self, request, admission_id):
        admission, fields = self.admission(admission_id), dict(self.valid(s.SummaryInputSerializer))
        discharge.save_summary(
            admission_id=admission.pk, expected_version=fields.pop("version"), fields=fields, **self.scope())
        return self.answer(admission)


class SummarySignView(SummaryView):
    http_method_names = ["post", "options"]

    @extend_schema(request=s.ExpectedVersionSerializer, responses=s.SummarySerializer)
    def post(self, request, admission_id):
        admission = self.admission(admission_id)
        discharge.sign_summary(admission_id=admission.pk,
                               expected_version=self.valid(s.ExpectedVersionSerializer)["version"], **self.scope())
        return self.answer(admission)


class SummaryAddendumView(SummaryView):
    http_method_names = ["post", "options"]

    @extend_schema(request=s.AddendumInputSerializer, responses=s.SummarySerializer)
    def post(self, request, admission_id):
        admission = self.admission(admission_id)
        discharge.add_summary_addendum(
            admission_id=admission.pk, **self.valid(s.AddendumInputSerializer), **self.scope())
        return self.answer(admission)


LEAVING = ("ipd.clear_settlement", "ipd.gate_pass", "cashier.write", "ipd.read")


class LeavingView(FacilityView):
    access = {"GET": LEAVING}

    @extend_schema(responses=s.LeavingRowSerializer(many=True))
    def get(self, request):
        """Patients who left the ward and still need clearance or a gate pass."""
        rows = selectors.leaving_rows(request, self.facility, LEAVING)
        self.viewed("ipd.leaving.listed", count=len(rows))
        return Response(s.LeavingRowSerializer(rows, many=True).data)


class ClearanceView(FacilityView):
    access = {"POST": ("ipd.clear_settlement",)}

    @extend_schema(request=s.ReasonSerializer, responses={201: s.ClearanceSerializer})
    def post(self, request, admission_id):
        row = discharge.approve_settlement(
            admission_id=self.admission(admission_id).pk, **self.valid(s.ReasonSerializer), **self.scope())
        return Response(s.ClearanceSerializer(row).data, status=CREATED)


class GatePassView(FacilityView):
    access = {"POST": ("ipd.gate_pass",)}

    @extend_schema(request=s.GatePassInputSerializer, responses={201: s.GatePassSerializer})
    def post(self, request, admission_id):
        row = discharge.issue_gate_pass(
            admission_id=self.admission(admission_id).pk, **self.valid(s.GatePassInputSerializer), **self.scope())
        return Response(s.GatePassSerializer(row).data, status=CREATED)
