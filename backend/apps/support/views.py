"""API views for all 7 P3 support modules. Business rules live in services.py."""
from datetime import date

from django.core.exceptions import ValidationError as DjangoValidationError
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.identity.access import department_for_request, facility_for_request, user_has_permission
from apps.identity.permissions import require_module, require_permission

from . import selectors, serializers as s, services
from .models import (
    AmbulanceTrip,
    AmbulanceVehicle,
    BirthRegister,
    BreakdownTicket,
    CleaningTask,
    CodingReview,
    DeathRegister,
    DietOrder,
    DietType,
    EquipmentAsset,
    FeedbackEntry,
    InstrumentTray,
    LaundryBatch,
    MaintenanceSchedule,
    RecordFolder,
    SterilisationCycle,
    SteriliserMachine,
    TrayIssue,
)

CREATED = status.HTTP_201_CREATED


def _any_of(*codes):
    class AnyPermission(BasePermission):
        message = "You do not have permission to perform this action."

        def has_permission(self, request, view):
            facility, department = facility_for_request(request), department_for_request(request)
            return any(
                user_has_permission(request.user, code, facility=facility, department=department)
                for code in codes[:-1]
            ) or require_permission(codes[-1])().has_permission(request, view)

    return AnyPermission


class SupportView(APIView):
    module_code: str = ""
    access: dict = {}

    def get_permissions(self):
        codes = self.access.get(self.request.method) or (f"{self.module_code}.read",)
        return [require_module(self.module_code)(), _any_of(*codes)()]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        self.facility = facility_for_request(request)
        if self.facility is None:
            raise PermissionDenied("Select a facility you are authorized to access.")

    def handle_exception(self, exc):
        if isinstance(exc, services.SupportConflict):
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        if isinstance(exc, services.SupportError):
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        if isinstance(exc, DjangoValidationError):
            return Response({"detail": " ".join(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)
        return super().handle_exception(exc)

    def valid(self, serializer_class):
        ser = serializer_class(data=self.request.data)
        ser.is_valid(raise_exception=True)
        return ser.validated_data

    def scope(self):
        return {"facility": self.facility, "user": self.request.user, "request": self.request}


# ---------------------------------------------------------------- CSSD

class CssdView(SupportView):
    module_code = "cssd"
    access = {"GET": ("cssd.read",), "POST": ("cssd.write",)}


class SteriliserMachineListView(CssdView):
    @extend_schema(responses=s.SteriliserMachineSerializer(many=True))
    def get(self, request):
        rows = SteriliserMachine.objects.filter(facility=self.facility)
        return Response(s.SteriliserMachineSerializer(rows, many=True).data)

    @extend_schema(request=s.SteriliserMachineInputSerializer, responses={201: s.SteriliserMachineSerializer})
    def post(self, request):
        row = services.create_steriliser_machine(**self.valid(s.SteriliserMachineInputSerializer), **self.scope())
        return Response(s.SteriliserMachineSerializer(row).data, status=CREATED)


class InstrumentTrayListView(CssdView):
    @extend_schema(responses=s.InstrumentTraySerializer(many=True))
    def get(self, request):
        rows = InstrumentTray.objects.filter(facility=self.facility).select_related("department", "current_cycle")
        return Response(s.InstrumentTraySerializer(rows, many=True).data)

    @extend_schema(request=s.InstrumentTrayInputSerializer, responses={201: s.InstrumentTraySerializer})
    def post(self, request):
        row = services.create_instrument_tray(**self.valid(s.InstrumentTrayInputSerializer), **self.scope())
        return Response(s.InstrumentTraySerializer(row).data, status=CREATED)


class SterilisationCycleListView(CssdView):
    @extend_schema(responses=s.SterilisationCycleSerializer(many=True))
    def get(self, request):
        rows = (
            SterilisationCycle.objects.filter(facility=self.facility)
            .select_related("machine")
            .prefetch_related("cycle_trays__tray")[:100]
        )
        return Response(s.SterilisationCycleSerializer(rows, many=True).data)

    @extend_schema(request=s.StartCycleInputSerializer, responses={201: s.SterilisationCycleSerializer})
    def post(self, request):
        row = services.start_sterilisation_cycle(**self.valid(s.StartCycleInputSerializer), **self.scope())
        row = SterilisationCycle.objects.select_related("machine").prefetch_related("cycle_trays__tray").get(pk=row.pk)
        return Response(s.SterilisationCycleSerializer(row).data, status=CREATED)


class CompleteSterilisationCycleView(CssdView):
    @extend_schema(request=s.CompleteCycleInputSerializer, responses=s.SterilisationCycleSerializer)
    def post(self, request, cycle_id):
        row = services.complete_sterilisation_cycle(
            cycle_id=cycle_id, **self.valid(s.CompleteCycleInputSerializer), **self.scope()
        )
        row = SterilisationCycle.objects.select_related("machine").prefetch_related("cycle_trays__tray").get(pk=row.pk)
        return Response(s.SterilisationCycleSerializer(row).data)


class TrayIssueListView(CssdView):
    @extend_schema(responses=s.TrayIssueSerializer(many=True))
    def get(self, request):
        rows = selectors.visible_patient_rows(
            TrayIssue.objects.filter(facility=self.facility)
            .select_related("tray", "cycle", "patient", "operation"),
            request,
            self.facility,
            allow_null=True,
        )[:100]
        return Response(s.TrayIssueSerializer(rows, many=True).data)

    @extend_schema(request=s.IssueTrayInputSerializer, responses={201: s.TrayIssueSerializer})
    def post(self, request):
        row = services.issue_tray(**self.valid(s.IssueTrayInputSerializer), **self.scope())
        row = TrayIssue.objects.select_related("tray", "cycle", "patient", "operation").get(pk=row.pk)
        return Response(s.TrayIssueSerializer(row).data, status=CREATED)


class ReturnTrayIssueView(CssdView):
    @extend_schema(request=s.ReturnTrayInputSerializer, responses=s.TrayIssueSerializer)
    def post(self, request, issue_id):
        row = services.return_tray(issue_id=issue_id, **self.valid(s.ReturnTrayInputSerializer), **self.scope())
        row = TrayIssue.objects.select_related("tray", "cycle", "patient", "operation").get(pk=row.pk)
        return Response(s.TrayIssueSerializer(row).data)


# ---------------------------------------------------------------- Dietary

class DietaryView(SupportView):
    module_code = "dietary"
    access = {"GET": ("dietary.read",), "POST": ("dietary.write",)}


class DietTypeListView(DietaryView):
    @extend_schema(responses=s.DietTypeSerializer(many=True))
    def get(self, request):
        rows = DietType.objects.filter(facility=self.facility)
        return Response(s.DietTypeSerializer(rows, many=True).data)

    @extend_schema(request=s.DietTypeInputSerializer, responses={201: s.DietTypeSerializer})
    def post(self, request):
        row = services.create_diet_type(**self.valid(s.DietTypeInputSerializer), **self.scope())
        return Response(s.DietTypeSerializer(row).data, status=CREATED)


class DietOrderListView(DietaryView):
    @extend_schema(responses=s.DietOrderSerializer(many=True))
    def get(self, request):
        rows = selectors.visible_patient_rows(
            DietOrder.objects.filter(facility=self.facility)
            .select_related("patient", "diet_type", "admission__encounter"),
            request,
            self.facility,
            allow_null=False,
        )[:100]
        return Response(s.DietOrderSerializer(rows, many=True).data)

    @extend_schema(request=s.DietOrderInputSerializer, responses={201: s.DietOrderSerializer})
    def post(self, request):
        row = services.place_diet_order(**self.valid(s.DietOrderInputSerializer), **self.scope())
        row = DietOrder.objects.select_related("patient", "diet_type", "admission__encounter").get(pk=row.pk)
        return Response(s.DietOrderSerializer(row).data, status=CREATED)


class StopDietOrderView(DietaryView):
    @extend_schema(request=None, responses=s.DietOrderSerializer)
    def post(self, request, order_id):
        row = services.stop_diet_order(order_id=order_id, **self.scope())
        row = DietOrder.objects.select_related("patient", "diet_type", "admission__encounter").get(pk=row.pk)
        return Response(s.DietOrderSerializer(row).data)


class KitchenMealListView(DietaryView):
    @extend_schema(
        parameters=[
            OpenApiParameter("meal_date", OpenApiTypes.DATE, required=False),
            OpenApiParameter("meal_slot", OpenApiTypes.STR, required=False),
            OpenApiParameter("ward_id", OpenApiTypes.UUID, required=False),
        ],
        responses=s.KitchenMealRowSerializer(many=True),
    )
    def get(self, request):
        raw_date = request.query_params.get("meal_date")
        meal_date = date.fromisoformat(raw_date) if raw_date else None
        meal_slot = request.query_params.get("meal_slot") or None
        ward_id = request.query_params.get("ward_id") or None
        rows = selectors.kitchen_meal_list(
            request, self.facility, meal_date=meal_date, meal_slot=meal_slot, ward_id=ward_id
        )
        return Response(s.KitchenMealRowSerializer(rows, many=True).data)

    @extend_schema(request=s.MealDeliveryInputSerializer, responses=s.MealDeliverySerializer)
    def post(self, request):
        data = self.valid(s.MealDeliveryInputSerializer)
        if "meal_date" not in data or data["meal_date"] is None:
            from django.utils import timezone
            data["meal_date"] = timezone.localdate()
        row = services.record_meal_delivery(**data, **self.scope())
        return Response(s.MealDeliverySerializer(row).data)


# ---------------------------------------------------------------- Housekeeping & Laundry

class HousekeepingView(SupportView):
    module_code = "housekeeping"
    access = {"GET": ("housekeeping.read",), "POST": ("housekeeping.write",)}


class CleaningTaskListView(HousekeepingView):
    @extend_schema(responses=s.CleaningTaskSerializer(many=True))
    def get(self, request):
        rows = (
            CleaningTask.objects.filter(facility=self.facility)
            .select_related("bed", "ward", "assigned_to__staff_profile")[:100]
        )
        return Response(s.CleaningTaskSerializer(rows, many=True).data)

    @extend_schema(request=s.CleaningTaskInputSerializer, responses={201: s.CleaningTaskSerializer})
    def post(self, request):
        row = services.create_cleaning_task(**self.valid(s.CleaningTaskInputSerializer), **self.scope())
        row = CleaningTask.objects.select_related("bed", "ward", "assigned_to__staff_profile").get(pk=row.pk)
        return Response(s.CleaningTaskSerializer(row).data, status=CREATED)


class CleaningTaskTransitionView(HousekeepingView):
    @extend_schema(request=s.CleaningTaskTransitionSerializer, responses=s.CleaningTaskSerializer)
    def post(self, request, task_id):
        data = self.valid(s.CleaningTaskTransitionSerializer)
        row = services.advance_cleaning_task(
            task_id=task_id,
            target_status=data["status"],
            assigned_to_id=data.get("assigned_to_id"),
            notes=data.get("notes", ""),
            **self.scope(),
        )
        row = CleaningTask.objects.select_related("bed", "ward", "assigned_to__staff_profile").get(pk=row.pk)
        return Response(s.CleaningTaskSerializer(row).data)


class LaundryBatchListView(HousekeepingView):
    @extend_schema(responses=s.LaundryBatchSerializer(many=True))
    def get(self, request):
        rows = LaundryBatch.objects.filter(facility=self.facility).select_related("ward", "department")[:100]
        return Response(s.LaundryBatchSerializer(rows, many=True).data)

    @extend_schema(request=s.LaundryBatchInputSerializer, responses={201: s.LaundryBatchSerializer})
    def post(self, request):
        row = services.create_laundry_batch(**self.valid(s.LaundryBatchInputSerializer), **self.scope())
        row = LaundryBatch.objects.select_related("ward", "department").get(pk=row.pk)
        return Response(s.LaundryBatchSerializer(row).data, status=CREATED)


class LaundryBatchTransitionView(HousekeepingView):
    @extend_schema(request=s.LaundryBatchTransitionSerializer, responses=s.LaundryBatchSerializer)
    def post(self, request, batch_id):
        data = self.valid(s.LaundryBatchTransitionSerializer)
        row = services.advance_laundry_batch(
            batch_id=batch_id,
            target_status=data["status"],
            returned_count=data.get("returned_count"),
            notes=data.get("notes", ""),
            **self.scope(),
        )
        row = LaundryBatch.objects.select_related("ward", "department").get(pk=row.pk)
        return Response(s.LaundryBatchSerializer(row).data)


# ---------------------------------------------------------------- Ambulance

class AmbulanceView(SupportView):
    module_code = "ambulance"
    access = {"GET": ("ambulance.read",), "POST": ("ambulance.write",)}


class AmbulanceVehicleListView(AmbulanceView):
    @extend_schema(responses=s.AmbulanceVehicleSerializer(many=True))
    def get(self, request):
        rows = AmbulanceVehicle.objects.filter(facility=self.facility)
        return Response(s.AmbulanceVehicleSerializer(rows, many=True).data)

    @extend_schema(request=s.AmbulanceVehicleInputSerializer, responses={201: s.AmbulanceVehicleSerializer})
    def post(self, request):
        row = services.create_ambulance_vehicle(**self.valid(s.AmbulanceVehicleInputSerializer), **self.scope())
        return Response(s.AmbulanceVehicleSerializer(row).data, status=CREATED)


class AmbulanceTripListView(AmbulanceView):
    @extend_schema(responses=s.AmbulanceTripSerializer(many=True))
    def get(self, request):
        rows = selectors.visible_patient_rows(
            AmbulanceTrip.objects.filter(facility=self.facility).select_related("vehicle", "patient"),
            request,
            self.facility,
            allow_null=True,
        )[:100]
        return Response(s.AmbulanceTripSerializer(rows, many=True).data)

    @extend_schema(request=s.AmbulanceTripInputSerializer, responses={201: s.AmbulanceTripSerializer})
    def post(self, request):
        row = services.dispatch_ambulance_trip(**self.valid(s.AmbulanceTripInputSerializer), **self.scope())
        row = AmbulanceTrip.objects.select_related("vehicle", "patient").get(pk=row.pk)
        return Response(s.AmbulanceTripSerializer(row).data, status=CREATED)


class AmbulanceTripActionView(AmbulanceView):
    @extend_schema(request=s.AmbulanceTripActionInputSerializer, responses=s.AmbulanceTripSerializer)
    def post(self, request, trip_id):
        row = services.update_ambulance_trip(trip_id=trip_id, **self.valid(s.AmbulanceTripActionInputSerializer), **self.scope())
        row = AmbulanceTrip.objects.select_related("vehicle", "patient").get(pk=row.pk)
        return Response(s.AmbulanceTripSerializer(row).data)


# ---------------------------------------------------------------- Biomedical

class BiomedicalView(SupportView):
    module_code = "biomedical"
    access = {"GET": ("biomedical.read",), "POST": ("biomedical.write",)}


class EquipmentAssetListView(BiomedicalView):
    @extend_schema(responses=s.EquipmentAssetSerializer(many=True))
    def get(self, request):
        rows = EquipmentAsset.objects.filter(facility=self.facility).select_related("department", "ward")
        return Response(s.EquipmentAssetSerializer(rows, many=True).data)

    @extend_schema(request=s.EquipmentAssetInputSerializer, responses={201: s.EquipmentAssetSerializer})
    def post(self, request):
        row = services.create_equipment_asset(**self.valid(s.EquipmentAssetInputSerializer), **self.scope())
        row = EquipmentAsset.objects.select_related("department", "ward").get(pk=row.pk)
        return Response(s.EquipmentAssetSerializer(row).data, status=CREATED)


class MaintenanceScheduleListView(BiomedicalView):
    @extend_schema(responses=s.MaintenanceScheduleSerializer(many=True))
    def get(self, request):
        rows = MaintenanceSchedule.objects.filter(facility=self.facility).select_related("asset")
        return Response(s.MaintenanceScheduleSerializer(rows, many=True).data)

    @extend_schema(request=s.MaintenanceScheduleInputSerializer, responses={201: s.MaintenanceScheduleSerializer})
    def post(self, request):
        row = services.create_maintenance_schedule(**self.valid(s.MaintenanceScheduleInputSerializer), **self.scope())
        row = MaintenanceSchedule.objects.select_related("asset").get(pk=row.pk)
        return Response(s.MaintenanceScheduleSerializer(row).data, status=CREATED)


class CompleteMaintenanceView(BiomedicalView):
    @extend_schema(request=s.CompleteMaintenanceInputSerializer, responses=s.MaintenanceScheduleSerializer)
    def post(self, request, schedule_id):
        row = services.complete_maintenance_schedule(
            schedule_id=schedule_id, **self.valid(s.CompleteMaintenanceInputSerializer), **self.scope()
        )
        row = MaintenanceSchedule.objects.select_related("asset").get(pk=row.pk)
        return Response(s.MaintenanceScheduleSerializer(row).data)


class BreakdownTicketListView(BiomedicalView):
    @extend_schema(responses=s.BreakdownTicketSerializer(many=True))
    def get(self, request):
        rows = BreakdownTicket.objects.filter(facility=self.facility).select_related("asset", "assigned_to__staff_profile")[:100]
        return Response(s.BreakdownTicketSerializer(rows, many=True).data)

    @extend_schema(request=s.OpenBreakdownInputSerializer, responses={201: s.BreakdownTicketSerializer})
    def post(self, request):
        row = services.open_breakdown_ticket(**self.valid(s.OpenBreakdownInputSerializer), **self.scope())
        row = BreakdownTicket.objects.select_related("asset", "assigned_to__staff_profile").get(pk=row.pk)
        return Response(s.BreakdownTicketSerializer(row).data, status=CREATED)


class BreakdownTicketActionView(BiomedicalView):
    @extend_schema(request=s.BreakdownActionSerializer, responses=s.BreakdownTicketSerializer)
    def post(self, request, ticket_id):
        row = services.update_breakdown_ticket(
            ticket_id=ticket_id, **self.valid(s.BreakdownActionSerializer), **self.scope()
        )
        row = BreakdownTicket.objects.select_related("asset", "assigned_to__staff_profile").get(pk=row.pk)
        return Response(s.BreakdownTicketSerializer(row).data)


# ---------------------------------------------------------------- MRD

class MrdView(SupportView):
    module_code = "mrd"
    access = {"GET": ("mrd.read",), "POST": ("mrd.write",)}


class RecordFolderListView(MrdView):
    @extend_schema(responses=s.RecordFolderSerializer(many=True))
    def get(self, request):
        rows = selectors.visible_patient_rows(
            RecordFolder.objects.filter(facility=self.facility).select_related("patient"),
            request,
            self.facility,
            allow_null=False,
        )[:100]
        return Response(s.RecordFolderSerializer(rows, many=True).data)

    @extend_schema(request=s.RecordFolderInputSerializer, responses={201: s.RecordFolderSerializer})
    def post(self, request):
        row = services.create_record_folder(**self.valid(s.RecordFolderInputSerializer), **self.scope())
        row = RecordFolder.objects.select_related("patient").get(pk=row.pk)
        return Response(s.RecordFolderSerializer(row).data, status=CREATED)


class BorrowRecordFolderView(MrdView):
    @extend_schema(request=s.BorrowFolderInputSerializer, responses=s.RecordFolderSerializer)
    def post(self, request, folder_id):
        row = services.borrow_record_folder(folder_id=folder_id, **self.valid(s.BorrowFolderInputSerializer), **self.scope())
        row = RecordFolder.objects.select_related("patient").get(pk=row.pk)
        return Response(s.RecordFolderSerializer(row).data)


class ReturnRecordFolderView(MrdView):
    @extend_schema(request=s.ReturnFolderInputSerializer, responses=s.RecordFolderSerializer)
    def post(self, request, folder_id):
        row = services.return_record_folder(folder_id=folder_id, **self.valid(s.ReturnFolderInputSerializer), **self.scope())
        row = RecordFolder.objects.select_related("patient").get(pk=row.pk)
        return Response(s.RecordFolderSerializer(row).data)


class CodingReviewListView(MrdView):
    @extend_schema(responses=s.CodingReviewSerializer(many=True))
    def get(self, request):
        rows = selectors.visible_patient_rows(
            CodingReview.objects.filter(facility=self.facility).select_related("encounter", "patient"),
            request,
            self.facility,
            allow_null=False,
        )[:100]
        return Response(s.CodingReviewSerializer(rows, many=True).data)

    @extend_schema(request=s.CodingReviewInputSerializer, responses={201: s.CodingReviewSerializer})
    def post(self, request):
        row = services.save_coding_review(**self.valid(s.CodingReviewInputSerializer), **self.scope())
        row = CodingReview.objects.select_related("encounter", "patient").get(pk=row.pk)
        return Response(s.CodingReviewSerializer(row).data, status=CREATED)


class BirthRegisterListView(MrdView):
    @extend_schema(responses=s.BirthRegisterSerializer(many=True))
    def get(self, request):
        from django.db.models import Q
        from apps.patients.selectors import authorized_patients
        allowed = authorized_patients(request, self.facility).values("pk")
        rows = BirthRegister.objects.filter(facility=self.facility).filter(
            Q(mother__in=allowed) | Q(mother__isnull=True)
        ).select_related("mother")[:100]
        return Response(s.BirthRegisterSerializer(rows, many=True).data)

    @extend_schema(request=s.BirthRegisterInputSerializer, responses={201: s.BirthRegisterSerializer})
    def post(self, request):
        row = services.create_birth_register(**self.valid(s.BirthRegisterInputSerializer), **self.scope())
        row = BirthRegister.objects.select_related("mother").get(pk=row.pk)
        return Response(s.BirthRegisterSerializer(row).data, status=CREATED)


class DeathRegisterListView(MrdView):
    @extend_schema(responses=s.DeathRegisterSerializer(many=True))
    def get(self, request):
        rows = selectors.visible_patient_rows(
            DeathRegister.objects.filter(facility=self.facility).select_related("patient"),
            request,
            self.facility,
            allow_null=True,
        )[:100]
        return Response(s.DeathRegisterSerializer(rows, many=True).data)

    @extend_schema(request=s.DeathRegisterInputSerializer, responses={201: s.DeathRegisterSerializer})
    def post(self, request):
        row = services.create_death_register(**self.valid(s.DeathRegisterInputSerializer), **self.scope())
        row = DeathRegister.objects.select_related("patient").get(pk=row.pk)
        return Response(s.DeathRegisterSerializer(row).data, status=CREATED)


# ---------------------------------------------------------------- Feedback & Grievances

class FeedbackView(SupportView):
    module_code = "feedback"
    access = {"GET": ("feedback.read",), "POST": ("feedback.write",), "PUT": ("feedback.write",)}


class FeedbackConfigView(FeedbackView):
    @extend_schema(responses=s.FeedbackConfigSerializer)
    def get(self, request):
        cfg = selectors.feedback_config_for(self.facility)
        return Response(
            s.FeedbackConfigSerializer(cfg).data if cfg else {"praise_sla_hours": None, "complaint_sla_hours": None, "grievance_sla_hours": None}
        )

    @extend_schema(request=s.FeedbackConfigInputSerializer, responses=s.FeedbackConfigSerializer)
    def put(self, request):
        cfg = services.save_feedback_config(**self.valid(s.FeedbackConfigInputSerializer), **self.scope())
        return Response(s.FeedbackConfigSerializer(cfg).data)


class FeedbackEntryListView(FeedbackView):
    @extend_schema(responses=s.FeedbackEntrySerializer(many=True))
    def get(self, request):
        rows = selectors.visible_patient_rows(
            FeedbackEntry.objects.filter(facility=self.facility).select_related("patient"),
            request,
            self.facility,
            allow_null=True,
        )[:100]
        return Response(s.FeedbackEntrySerializer(rows, many=True).data)

    @extend_schema(request=s.FeedbackEntryInputSerializer, responses={201: s.FeedbackEntrySerializer})
    def post(self, request):
        row = services.create_feedback_entry(**self.valid(s.FeedbackEntryInputSerializer), **self.scope())
        row = FeedbackEntry.objects.select_related("patient").get(pk=row.pk)
        return Response(s.FeedbackEntrySerializer(row).data, status=CREATED)


class FeedbackEntryUpdateView(FeedbackView):
    @extend_schema(request=s.FeedbackUpdateInputSerializer, responses=s.FeedbackEntrySerializer)
    def post(self, request, entry_id):
        row = services.update_feedback_entry(
            entry_id=entry_id, **self.valid(s.FeedbackUpdateInputSerializer), **self.scope()
        )
        row = FeedbackEntry.objects.select_related("patient").get(pk=row.pk)
        return Response(s.FeedbackEntrySerializer(row).data)
