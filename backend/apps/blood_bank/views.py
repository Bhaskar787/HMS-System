from django.core.exceptions import ValidationError as DjangoValidationError
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.emergency.views import _any_of
from apps.identity.access import facility_for_request
from apps.identity.permissions import require_module

from . import selectors, serializers as s, services
from .models import BloodBankSettings, BloodComponent, BloodDonation, BloodDonor

CREATED = status.HTTP_201_CREATED


class BloodBankView(APIView):
    access: dict[str, tuple[str, ...]] = {}
    default_access: tuple[str, ...] = ("blood_bank.read",)

    def get_permissions(self):
        codes = self.access.get(self.request.method) or self.default_access
        return [require_module("blood_bank")(), _any_of(*codes)()]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        self.facility = facility_for_request(request)
        if self.facility is None:
            raise PermissionDenied("Select a facility you are authorized to access.")

    def handle_exception(self, exc):
        if isinstance(exc, services.BloodBankConflict):
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        if isinstance(exc, services.BloodBankError):
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        if isinstance(exc, DjangoValidationError):
            return Response({"detail": " ".join(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)
        return super().handle_exception(exc)

    def valid(self, serializer_class):
        payload = serializer_class(data=self.request.data)
        payload.is_valid(raise_exception=True)
        return payload.validated_data

    def request_for(self, request_id):
        row = selectors.visible_requests(self.request, self.facility).filter(pk=request_id).first()
        if row is None:
            raise NotFound("Blood request not found.")
        return row


class SettingsView(BloodBankView):
    access = {
        "GET": ("blood_bank.read", "blood_bank.write", "blood_bank.approve", "blood_bank.configure"),
        "PUT": ("blood_bank.configure", "blood_bank.approve"),
    }

    @extend_schema(responses=s.BloodBankSettingsSerializer)
    def get(self, request):
        cfg = BloodBankSettings.objects.filter(facility=self.facility).first()
        if not cfg:
            return Response({
                "min_haemoglobin_g_dl": None,
                "min_weight_kg": None,
                "min_donation_interval_days": None,
                "crossmatch_validity_hours": None,
            })
        return Response(s.BloodBankSettingsSerializer(cfg).data)

    @extend_schema(request=s.BloodBankSettingsSerializer, responses=s.BloodBankSettingsSerializer)
    def put(self, request):
        cfg = services.save_settings(facility=self.facility, **self.valid(s.BloodBankSettingsSerializer))
        return Response(s.BloodBankSettingsSerializer(cfg).data)


class DonorListView(BloodBankView):
    access = {
        "GET": ("blood_bank.read", "blood_bank.write", "blood_bank.approve"),
        "POST": ("blood_bank.write",),
    }

    @extend_schema(responses=s.BloodDonorSerializer(many=True))
    def get(self, request):
        rows = BloodDonor.objects.filter(facility=self.facility).prefetch_related("screenings")[:100]
        return Response(s.BloodDonorSerializer(rows, many=True).data)

    @extend_schema(request=s.BloodDonorInputSerializer, responses={201: s.BloodDonorSerializer})
    def post(self, request):
        row = services.register_donor(facility=self.facility, **self.valid(s.BloodDonorInputSerializer))
        return Response(s.BloodDonorSerializer(row).data, status=CREATED)


class DonorScreeningView(BloodBankView):
    access = {"POST": ("blood_bank.write",)}

    @extend_schema(request=s.DonorScreeningInputSerializer, responses={201: s.DonorScreeningSerializer})
    def post(self, request, donor_id):
        row = services.record_donor_screening(
            facility=self.facility, donor_id=donor_id, actor=request.user, request=request,
            **self.valid(s.DonorScreeningInputSerializer),
        )
        return Response(s.DonorScreeningSerializer(row).data, status=CREATED)


class DonationListView(BloodBankView):
    access = {
        "GET": ("blood_bank.read", "blood_bank.write", "blood_bank.approve"),
        "POST": ("blood_bank.write",),
    }

    @extend_schema(responses=s.BloodDonationSerializer(many=True))
    def get(self, request):
        rows = BloodDonation.objects.filter(facility=self.facility).select_related("donor").prefetch_related(
            "components"
        )[:100]
        return Response(s.BloodDonationSerializer(rows, many=True).data)

    @extend_schema(request=s.CollectDonationInputSerializer, responses={201: s.BloodDonationSerializer})
    def post(self, request):
        row = services.collect_donation(
            facility=self.facility, actor=request.user, request=request,
            **self.valid(s.CollectDonationInputSerializer),
        )
        row = BloodDonation.objects.select_related("donor").prefetch_related("components").get(pk=row.pk)
        return Response(s.BloodDonationSerializer(row).data, status=CREATED)


class TtiScreeningView(BloodBankView):
    access = {"POST": ("blood_bank.write", "blood_bank.approve")}

    @extend_schema(request=s.TtiScreeningInputSerializer, responses=s.BloodDonationSerializer)
    def post(self, request, donation_id):
        row = services.record_tti_screening(
            facility=self.facility, donation_id=donation_id, actor=request.user, request=request,
            **self.valid(s.TtiScreeningInputSerializer),
        )
        row = BloodDonation.objects.select_related("donor").prefetch_related("components").get(pk=row.pk)
        return Response(s.BloodDonationSerializer(row).data)


class ComponentListView(BloodBankView):
    access = {
        "GET": ("blood_bank.read", "blood_bank.write", "blood_bank.approve"),
        "POST": ("blood_bank.write",),
    }

    @extend_schema(
        parameters=[
            OpenApiParameter("status", str, required=False),
            OpenApiParameter("component_type", str, required=False),
            OpenApiParameter("abo_group", str, required=False),
        ],
        responses=s.BloodComponentSerializer(many=True),
    )
    def get(self, request):
        qs = BloodComponent.objects.filter(facility=self.facility).select_related("donation")
        if status_param := request.query_params.get("status"):
            qs = qs.filter(status=status_param)
        if comp_type := request.query_params.get("component_type"):
            qs = qs.filter(component_type=comp_type)
        if abo := request.query_params.get("abo_group"):
            qs = qs.filter(abo_group=abo)
        return Response(s.BloodComponentSerializer(qs[:200], many=True).data)

    @extend_schema(request=s.RegisterComponentInputSerializer, responses={201: s.BloodComponentSerializer})
    def post(self, request):
        row = services.register_component(facility=self.facility, **self.valid(s.RegisterComponentInputSerializer))
        return Response(s.BloodComponentSerializer(row).data, status=CREATED)


class ComponentReleaseView(BloodBankView):
    access = {"POST": ("blood_bank.approve",)}

    @extend_schema(request=None, responses=s.BloodComponentSerializer)
    def post(self, request, component_id):
        row = services.release_component(
            facility=self.facility, component_id=component_id, actor=request.user, request=request
        )
        return Response(s.BloodComponentSerializer(row).data)


class ComponentDiscardView(BloodBankView):
    access = {"POST": ("blood_bank.write", "blood_bank.approve")}

    @extend_schema(request=s.DiscardComponentInputSerializer, responses=s.BloodComponentSerializer)
    def post(self, request, component_id):
        row = services.discard_component(
            facility=self.facility, component_id=component_id, actor=request.user, request=request,
            **self.valid(s.DiscardComponentInputSerializer),
        )
        return Response(s.BloodComponentSerializer(row).data)


class ExpiryAlertsView(BloodBankView):
    access = {"GET": ("blood_bank.read", "blood_bank.write", "blood_bank.approve")}

    @extend_schema(responses=s.ExpiryAlertsSerializer)
    def get(self, request):
        return Response(selectors.expiry_alerts(self.facility))


class BloodRequestListView(BloodBankView):
    access = {
        "GET": ("blood_bank.read", "blood_bank.request", "blood_bank.write", "blood_bank.approve", "blood_bank.transfuse"),
        "POST": ("blood_bank.request", "blood_bank.write"),
    }

    @extend_schema(
        parameters=[OpenApiParameter("status", str, required=False)],
        responses=s.BloodRequestSerializer(many=True),
    )
    def get(self, request):
        qs = selectors.visible_requests(request, self.facility)
        if status_param := request.query_params.get("status"):
            qs = qs.filter(status=status_param)
        return Response(s.BloodRequestSerializer(qs[:100], many=True).data)

    @extend_schema(request=s.BloodRequestInputSerializer, responses={201: s.BloodRequestSerializer})
    def post(self, request):
        row = services.create_blood_request(
            facility=self.facility, actor=request.user, request=request, **self.valid(s.BloodRequestInputSerializer)
        )
        return Response(s.BloodRequestSerializer(self.request_for(row.pk)).data, status=CREATED)


class BloodRequestCancelView(BloodBankView):
    access = {"POST": ("blood_bank.request", "blood_bank.write", "blood_bank.approve")}

    @extend_schema(request=s.CancelRequestInputSerializer, responses=s.BloodRequestSerializer)
    def post(self, request, request_id):
        self.request_for(request_id)
        services.cancel_blood_request(
            facility=self.facility, request_id=request_id, actor=request.user, request=request,
            **self.valid(s.CancelRequestInputSerializer),
        )
        return Response(s.BloodRequestSerializer(self.request_for(request_id)).data)


class CrossMatchCreateView(BloodBankView):
    access = {"POST": ("blood_bank.write", "blood_bank.approve")}

    @extend_schema(request=s.CrossMatchInputSerializer, responses={201: s.CrossMatchSerializer})
    def post(self, request, request_id):
        self.request_for(request_id)
        row = services.perform_crossmatch(
            facility=self.facility, request_id=request_id, actor=request.user, request=request,
            **self.valid(s.CrossMatchInputSerializer),
        )
        return Response(s.CrossMatchSerializer(row).data, status=CREATED)


class CrossMatchReleaseView(BloodBankView):
    access = {"POST": ("blood_bank.write", "blood_bank.approve")}

    @extend_schema(request=None, responses=s.CrossMatchSerializer)
    def post(self, request, crossmatch_id):
        row = services.release_crossmatch(
            facility=self.facility, crossmatch_id=crossmatch_id, actor=request.user, request=request
        )
        return Response(s.CrossMatchSerializer(row).data)


class IssueUnitView(BloodBankView):
    access = {"POST": ("blood_bank.write", "blood_bank.approve")}

    @extend_schema(request=s.IssueUnitInputSerializer, responses={201: s.BloodIssueSerializer})
    def post(self, request, request_id):
        self.request_for(request_id)
        row = services.issue_blood_unit(
            facility=self.facility, request_id=request_id, actor=request.user, request=request,
            **self.valid(s.IssueUnitInputSerializer),
        )
        return Response(s.BloodIssueSerializer(row).data, status=CREATED)


class StartTransfusionView(BloodBankView):
    access = {"POST": ("blood_bank.transfuse", "blood_bank.write")}

    @extend_schema(request=s.StartTransfusionInputSerializer, responses={201: s.TransfusionRecordSerializer})
    def post(self, request, issue_id):
        row = services.start_transfusion(
            facility=self.facility, issue_id=issue_id, actor=request.user, request=request,
            **self.valid(s.StartTransfusionInputSerializer),
        )
        return Response(s.TransfusionRecordSerializer(row).data, status=CREATED)


class CompleteTransfusionView(BloodBankView):
    access = {"POST": ("blood_bank.transfuse", "blood_bank.write")}

    @extend_schema(request=s.CompleteTransfusionInputSerializer, responses=s.TransfusionRecordSerializer)
    def post(self, request, transfusion_id):
        row = services.complete_transfusion(
            facility=self.facility, transfusion_id=transfusion_id, actor=request.user, request=request,
            **self.valid(s.CompleteTransfusionInputSerializer),
        )
        return Response(s.TransfusionRecordSerializer(row).data)


class ReactionCreateView(BloodBankView):
    access = {"POST": ("blood_bank.transfuse", "blood_bank.write")}

    @extend_schema(request=s.ReactionInputSerializer, responses={201: s.TransfusionReactionSerializer})
    def post(self, request, transfusion_id):
        row = services.record_reaction(
            facility=self.facility, transfusion_id=transfusion_id, actor=request.user, request=request,
            **self.valid(s.ReactionInputSerializer),
        )
        return Response(s.TransfusionReactionSerializer(row).data, status=CREATED)
