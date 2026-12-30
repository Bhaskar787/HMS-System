"""Operating theatre API. Rules live in services; reads go through selectors.visible_operations."""
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework.exceptions import NotFound
from rest_framework.response import Response

from apps.core.models import Department
from apps.core.modules import is_module_enabled
from apps.identity.selectors import practitioner_for_user
from apps.ipd.selectors import doctors
from apps.ipd.views import CREATED, FacilityView

from . import selectors, serializers as s, services
from .models import ChecklistLine, Operation, Procedure, Theatre, TheatreEntry


class TheatreView(FacilityView):
    modules = ("ot",)
    default_access = ("ot.read",)

    def operation(self, operation_id):
        row = selectors.visible_operations(self.request, self.facility, self.codes()).filter(pk=operation_id).first()
        if row is None:
            raise NotFound("Operation not found.")
        return row

    def doctor(self, doctor_id):
        return doctors(self.facility).filter(pk=doctor_id).first() if doctor_id else None

    def seen(self, action, operation=None, **metadata):
        self.viewed(f"ot.{action}", operation, kind="operation", **metadata)


# ---------------------------------------------------------------- setup

class SetupView(TheatreView):
    access = {"GET": ("ot.configure", "ot.read", "ot.book"), "PUT": ("ot.configure",)}

    def current(self):
        facility = self.facility
        return Response(s.TheatreSetupSerializer({
            "charge_rule": selectors.charge_rule(facility), "theatres": Theatre.objects.filter(facility=facility),
            "procedures": Procedure.objects.filter(facility=facility), "checklist": ChecklistLine.objects.filter(facility=facility),
            "missing": selectors.missing_setup(facility), "doctors": doctors(facility),
            "departments": Department.objects.filter(facility=facility, is_active=True, is_clinical=True),
        }).data)

    @extend_schema(operation_id="v1_ot_setup", responses=s.TheatreSetupSerializer)
    def get(self, request):
        return self.current()

    @extend_schema(operation_id="v1_ot_charge_rule", request=s.TheatreChargeRuleSerializer, responses=s.TheatreSetupSerializer)
    def put(self, request):
        """Choose how theatre time is counted. Applies to bookings from now on."""
        services.save_charge_rule(**self.valid(s.TheatreChargeRuleSerializer), **self.scope())
        return self.current()


class SetupListView(TheatreView):
    access = {"POST": ("ot.configure",)}
    http_method_names = ["post", "options"]
    kind = ""
    serializer = None

    def add(self):
        row = services.save_setup(kind=self.kind, **self.valid(self.serializer), **self.scope())
        return Response(self.serializer(row).data, status=CREATED)


class SetupRowView(TheatreView):
    access = {"PATCH": ("ot.configure",)}
    http_method_names = ["patch", "options"]
    kind = ""
    serializer = None

    def change(self, pk):
        if not services.SETUP[self.kind].objects.filter(pk=pk, facility=self.facility).exists():
            raise NotFound("Not found.")
        payload = self.serializer(data=self.request.data, partial=True)
        payload.is_valid(raise_exception=True)
        return Response(self.serializer(services.save_setup(
            kind=self.kind, pk=pk, **payload.validated_data, **self.scope())).data)


class TheatreListView(SetupListView):
    kind, serializer = "theatre", s.TheatreSerializer

    @extend_schema(request=s.TheatreSerializer, responses={201: s.TheatreSerializer})
    def post(self, request):
        return self.add()


class TheatreRowView(SetupRowView):
    kind, serializer = "theatre", s.TheatreChangeSerializer

    @extend_schema(request=s.TheatreChangeSerializer(partial=True), responses=s.TheatreChangeSerializer)
    def patch(self, request, pk):
        return self.change(pk)


class ProcedureListView(SetupListView):
    kind, serializer = "procedure", s.ProcedureSerializer

    @extend_schema(request=s.ProcedureSerializer, responses={201: s.ProcedureSerializer})
    def post(self, request):
        return self.add()


class ProcedureRowView(SetupRowView):
    kind, serializer = "procedure", s.ProcedureChangeSerializer

    @extend_schema(request=s.ProcedureChangeSerializer(partial=True), responses=s.ProcedureChangeSerializer)
    def patch(self, request, pk):
        return self.change(pk)


class ChecklistLineListView(SetupListView):
    kind, serializer = "checklist_line", s.ChecklistLineSerializer

    @extend_schema(request=s.ChecklistLineSerializer, responses={201: s.ChecklistLineSerializer})
    def post(self, request):
        return self.add()


class ChecklistLineRowView(SetupRowView):
    kind, serializer = "checklist_line", s.ChecklistLineChangeSerializer

    @extend_schema(request=s.ChecklistLineChangeSerializer(partial=True), responses=s.ChecklistLineChangeSerializer)
    def patch(self, request, pk):
        return self.change(pk)


# ---------------------------------------------------------------- the list and one operation

class OperationListView(TheatreView):
    access = {"POST": ("ot.book",)}

    @extend_schema(operation_id="v1_ot_operations_list", parameters=[s.OperationListQuerySerializer],
                   responses=s.OperationRowSerializer(many=True))
    def get(self, request):
        """One day's list, with everyone in the theatre, overdue or postponed. A search looks at all
        operations and returns the newest 100."""
        query = self.valid(s.OperationListQuerySerializer, request.query_params)
        search = query.get("search", "").strip()
        rows = selectors.operation_rows(selectors.in_view(
            selectors.visible_operations(request, self.facility), day=query.get("date") or timezone.localdate(),
            search=search)[:100 if search else 300])
        if search:
            self.seen("operation.searched", count=len(rows))
        else:
            self.viewed_poll("ot.list.viewed", kind="operation", count=len(rows))
        return Response(s.OperationRowSerializer(rows, many=True).data)

    @extend_schema(request=s.BookOperationSerializer, responses={201: s.OperationRowSerializer})
    def post(self, request):
        data = dict(self.valid(s.BookOperationSerializer))
        anaesthetist_id = data.pop("anaesthetist_id", None)
        anaesthetist = self.doctor(anaesthetist_id)
        if anaesthetist_id and anaesthetist is None:
            raise services.OtError("Choose an anaesthetist with a current registration at this facility.")
        operation = services.book(
            patient=self.patient(data.pop("patient_id")), department=self.department(data.pop("department_id")),
            surgeon=self.doctor(data.pop("surgeon_id")), anaesthetist=anaesthetist, **data, **self.scope())
        return Response(s.OperationRowSerializer(selectors.operation_rows([operation])[0]).data, status=CREATED)


class DetailBase(TheatreView):
    def detail(self, operation_id, **options):
        row = self.operation(operation_id)
        doctor = practitioner_for_user(self.request.user, self.facility)
        note = getattr(row, "note", None)
        admission = row.admission or selectors.open_admission(row.patient)
        by = "created_by__staff_profile"
        return Response(s.OperationDetailSerializer({
            **selectors.operation_rows([row])[0], "details": row.details, "booking_version": row.booking_version,
            "admission_id": admission.pk if admission else None, "entered_at": row.entered_at, "left_at": row.left_at,
            "closed_at": row.closed_at, "cancel_reason": row.cancel_reason,
            "is_surgeon": doctor is not None and doctor.pk == row.surgeon_id,
            "pre_op_done": selectors.pre_op_record(row) is not None, "consent_problem": selectors.consent_problem(row),
            "note_status": "none" if note is None else "signed" if note.signed_at else "draft",
            "booking_history": row.booking_history.select_related("theatre", "surgeon__staff", "anaesthetist__staff", by),
            "consents": row.consents.select_related("explained_by__staff", by),
            "checklists": row.checklists.select_related(by).prefetch_related("answers"),
            "entries": row.entries.select_related("correction", by), "implants": row.implants.select_related("correction", by),
            "return_record": getattr(row, "return_record", None),
        }).data, **options)


class OperationView(DetailBase):
    @extend_schema(responses=s.OperationDetailSerializer)
    def get(self, request, operation_id):
        response = self.detail(operation_id)
        self.seen("operation.viewed", self.operation(operation_id))
        return response


class BookingView(DetailBase):
    access = {"POST": ("ot.book",)}

    @extend_schema(request=s.ChangeBookingSerializer, responses=s.OperationDetailSerializer)
    def post(self, request, operation_id):
        """Move the operation, change its team, or postpone it without a new time."""
        operation, data = self.operation(operation_id), dict(self.valid(s.ChangeBookingSerializer))
        for role in ("surgeon", "anaesthetist"):
            if f"{role}_id" in data:
                doctor_id = data.pop(f"{role}_id")
                data[role] = self.doctor(doctor_id)
                if doctor_id and data[role] is None:
                    raise services.OtError("Choose a doctor with a current registration at this facility.")
        services.change_booking(operation_id=operation.pk, **data, **self.scope())
        return self.detail(operation_id)


class CancelView(DetailBase):
    access = {"POST": ("ot.book",)}

    @extend_schema(request=s.ReasonSerializer, responses=s.OperationDetailSerializer)
    def post(self, request, operation_id):
        services.cancel(operation_id=self.operation(operation_id).pk, **self.valid(s.ReasonSerializer), **self.scope())
        return self.detail(operation_id)


class TeamView(DetailBase):
    access = {"POST": ("ot.write",)}

    @extend_schema(request=s.TakeOverSerializer, responses=s.OperationDetailSerializer)
    def post(self, request, operation_id):
        """The signed-in doctor takes over as surgeon or anaesthetist."""
        services.take_over(operation_id=self.operation(operation_id).pk, **self.valid(s.TakeOverSerializer), **self.scope())
        return self.detail(operation_id)


class RecordView(DetailBase):
    """What theatre staff record. Everyone who may record may also open the operation."""

    access = {"POST": ("ot.record",)}


class ConsentView(RecordView):
    @extend_schema(request=s.OperationConsentInputSerializer, responses={201: s.OperationDetailSerializer})
    def post(self, request, operation_id):
        operation, data = self.operation(operation_id), dict(self.valid(s.OperationConsentInputSerializer))
        services.record_consent(
            operation_id=operation.pk, doctor=self.doctor(data.pop("doctor_id", None)), **data, **self.scope())
        return self.detail(operation_id, status=CREATED)


class ChecklistView(RecordView):
    @extend_schema(request=s.ConfirmStageSerializer, responses={201: s.OperationDetailSerializer})
    def post(self, request, operation_id):
        """Confirm the pre-op checklist, sign-in, time-out or sign-out, in that order."""
        services.confirm_stage(
            operation_id=self.operation(operation_id).pk, **self.valid(s.ConfirmStageSerializer), **self.scope())
        return self.detail(operation_id, status=CREATED)


class LeaveTheatreView(RecordView):
    @extend_schema(request=s.LeaveSerializer, responses=s.OperationDetailSerializer)
    def post(self, request, operation_id):
        """The patient goes to recovery; procedure and theatre time are charged."""
        services.leave_theatre(operation_id=self.operation(operation_id).pk, **self.valid(s.LeaveSerializer), **self.scope())
        return self.detail(operation_id)


class ReturnView(RecordView):
    @extend_schema(request=s.OperationReturnInputSerializer, responses=s.OperationDetailSerializer)
    def post(self, request, operation_id):
        services.return_patient(
            operation_id=self.operation(operation_id).pk, **self.valid(s.OperationReturnInputSerializer), **self.scope())
        return self.detail(operation_id)


class EntriesView(DetailBase):
    record = ""

    def add(self, operation_id):
        services.add_entry(operation_id=self.operation(operation_id).pk, record=self.record,
                           **self.valid(s.TheatreEntryInputSerializer), **self.scope())
        return self.detail(operation_id, status=CREATED)


class AnaesthesiaView(EntriesView):
    access = {"POST": ("ot.write",)}
    record = TheatreEntry.Record.ANAESTHESIA

    @extend_schema(request=s.TheatreEntryInputSerializer, responses={201: s.OperationDetailSerializer})
    def post(self, request, operation_id):
        return self.add(operation_id)


class RecoveryView(EntriesView):
    access = {"POST": ("ot.record",)}
    record = TheatreEntry.Record.RECOVERY

    @extend_schema(request=s.TheatreEntryInputSerializer, responses={201: s.OperationDetailSerializer})
    def post(self, request, operation_id):
        return self.add(operation_id)


class ImplantView(RecordView):
    @extend_schema(request=s.ImplantInputSerializer, responses={201: s.OperationDetailSerializer})
    def post(self, request, operation_id):
        """Record an implant, or correct one (quantity 0 withdraws it)."""
        services.record_implant(
            operation_id=self.operation(operation_id).pk, **self.valid(s.ImplantInputSerializer), **self.scope())
        return self.detail(operation_id, status=CREATED)


# ---------------------------------------------------------------- operation note

class NoteView(TheatreView):
    access = {method: ("ot.write",) for method in ("PUT", "POST")}

    def answer(self, operation_id):
        operation = Operation.objects.get(pk=operation_id)
        note, doctor = getattr(operation, "note", None), practitioner_for_user(self.request.user, self.facility)
        signed, mine = note is not None and note.signed_at is not None, doctor is not None and doctor.pk == operation.surgeon_id
        return Response(s.OperationNoteSerializer({
            "version": note.version if note else 0, "signed_at": note.signed_at if note else None,
            "signed_by_name": note.signed_by.staff.full_name if signed else "", "can_write": mine,
            "sections": note.versions.first() if note and (signed or mine) else None,
            "addenda": note.addenda.select_related("created_by__staff_profile") if signed else [],
        }).data)

    @extend_schema(responses=s.OperationNoteSerializer)
    def get(self, request, operation_id):
        self.seen("note.viewed", self.operation(operation_id))
        return self.answer(operation_id)

    @extend_schema(request=s.OperationNoteInputSerializer, responses=s.OperationNoteSerializer)
    def put(self, request, operation_id):
        operation, fields = self.operation(operation_id), dict(self.valid(s.OperationNoteInputSerializer))
        services.save_note(
            operation_id=operation.pk, expected_version=fields.pop("version"), fields=fields, **self.scope())
        return self.answer(operation_id)


class NoteSignView(NoteView):
    http_method_names = ["post", "options"]

    @extend_schema(request=s.ExpectedVersionSerializer, responses=s.OperationNoteSerializer)
    def post(self, request, operation_id):
        services.sign_note(operation_id=self.operation(operation_id).pk,
                           expected_version=self.valid(s.ExpectedVersionSerializer)["version"], **self.scope())
        return self.answer(operation_id)


class NoteAddendumView(NoteView):
    http_method_names = ["post", "options"]

    @extend_schema(request=s.AddendumInputSerializer, responses=s.OperationNoteSerializer)
    def post(self, request, operation_id):
        services.add_note_addendum(
            operation_id=self.operation(operation_id).pk, **self.valid(s.AddendumInputSerializer), **self.scope())
        return self.answer(operation_id)


# ---------------------------------------------------------------- implants

class ImplantBatchesView(TheatreView):
    access = {"GET": ("ot.record",)}

    @extend_schema(parameters=[s.SearchQuerySerializer], responses=s.ImplantBatchSerializer(many=True))
    def get(self, request):
        """Implants in the hospital's stores. Empty when stores is off."""
        query = self.valid(s.SearchQuerySerializer, request.query_params)["q"]
        rows = selectors.stock_batches(self.facility, query) if is_module_enabled(self.facility, "stores") else []
        return Response(s.ImplantBatchSerializer(rows, many=True).data)


class RecallView(TheatreView):
    access = {"GET": ("ot.recall",)}

    @extend_schema(parameters=[s.SearchQuerySerializer], responses=s.RecallSerializer)
    def get(self, request):
        """Who received an implant of this batch or serial number."""
        result = selectors.recall(request, self.facility, self.valid(s.SearchQuerySerializer, request.query_params)["q"])
        self.viewed("ot.implant.recall_searched", kind="implant", count=len(result["implants"]), hidden=result["hidden_count"])
        return Response(s.RecallSerializer(result).data)
