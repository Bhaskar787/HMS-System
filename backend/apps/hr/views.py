from django.core.exceptions import ValidationError as DjangoValidationError
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.errors import AppendOnlyError
from apps.emergency.views import _any_of
from apps.identity.access import facility_for_request
from apps.identity.models import StaffProfile
from apps.identity.permissions import require_module

from . import selectors, serializers as s, services
from .models import (
    AttendanceLog,
    ClinicalPrivilege,
    CredentialRecord,
    DutyRoster,
    PayRun,
    PayStructure,
    PayrollConfig,
    ShiftTemplate,
    StaffClearance,
)

CREATED = status.HTTP_201_CREATED


class HrView(APIView):
    access: dict[str, tuple[str, ...]] = {}
    default_access: tuple[str, ...] = ("hr.read",)

    def get_permissions(self):
        codes = self.access.get(self.request.method) or self.default_access
        return [require_module("hr")(), _any_of(*codes)()]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        self.facility = facility_for_request(request)
        if self.facility is None:
            raise PermissionDenied("Select a facility you are authorized to access.")

    def handle_exception(self, exc):
        if isinstance(exc, services.HrConflict):
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        if isinstance(exc, (services.HrError, AppendOnlyError)):
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        if isinstance(exc, DjangoValidationError):
            return Response({"detail": " ".join(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)
        return super().handle_exception(exc)

    def valid(self, serializer_class):
        payload = serializer_class(data=self.request.data)
        payload.is_valid(raise_exception=True)
        return payload.validated_data


class HrStaffListView(HrView):
    access = {"GET": ("hr.read", "hr.write", "hr.roster", "hr.payroll_run")}

    @extend_schema(responses=s.HrStaffSummarySerializer(many=True))
    def get(self, request):
        rows = StaffProfile.objects.filter(facility=self.facility).values(
            "id", "staff_code", "full_name", "designation", "department_id", "status"
        )
        return Response(s.HrStaffSummarySerializer(list(rows), many=True).data)


class CredentialListView(HrView):
    access = {
        "GET": ("hr.read", "hr.write"),
        "POST": ("hr.write",),
    }

    @extend_schema(responses=s.CredentialRecordSerializer(many=True))
    def get(self, request):
        rows = CredentialRecord.objects.filter(facility=self.facility).select_related("staff", "verified_by")
        return Response(s.CredentialRecordSerializer(rows, many=True).data)

    @extend_schema(request=s.CredentialInputSerializer, responses={201: s.CredentialRecordSerializer})
    def post(self, request):
        row = services.create_credential(facility=self.facility, **self.valid(s.CredentialInputSerializer))
        return Response(s.CredentialRecordSerializer(row).data, status=CREATED)


class CredentialVerifyView(HrView):
    access = {"POST": ("hr.write", "hr.configure")}

    @extend_schema(request=s.VerifyCredentialInputSerializer, responses=s.CredentialRecordSerializer)
    def post(self, request, credential_id):
        row = services.verify_credential(
            facility=self.facility, credential_id=credential_id, actor=request.user, request=request,
            **self.valid(s.VerifyCredentialInputSerializer),
        )
        return Response(s.CredentialRecordSerializer(row).data)


class CredentialAlertsView(HrView):
    access = {"GET": ("hr.read", "hr.write")}

    @extend_schema(responses=s.CredentialExpiryAlertsSerializer)
    def get(self, request):
        return Response(selectors.credential_expiry_alerts(self.facility))


class PrivilegeListView(HrView):
    access = {
        "GET": ("hr.read", "hr.write"),
        "POST": ("hr.write", "hr.configure"),
    }

    @extend_schema(responses=s.ClinicalPrivilegeSerializer(many=True))
    def get(self, request):
        rows = ClinicalPrivilege.objects.filter(facility=self.facility).select_related("staff", "granted_by")
        return Response(s.ClinicalPrivilegeSerializer(rows, many=True).data)

    @extend_schema(request=s.GrantPrivilegeInputSerializer, responses={201: s.ClinicalPrivilegeSerializer})
    def post(self, request):
        row = services.grant_privilege(
            facility=self.facility, actor=request.user, request=request,
            **self.valid(s.GrantPrivilegeInputSerializer),
        )
        return Response(s.ClinicalPrivilegeSerializer(row).data, status=CREATED)


class PrivilegeRevokeView(HrView):
    access = {"POST": ("hr.write", "hr.configure")}

    @extend_schema(request=s.RevokePrivilegeInputSerializer, responses=s.ClinicalPrivilegeSerializer)
    def post(self, request, privilege_id):
        row = services.revoke_privilege(
            facility=self.facility, privilege_id=privilege_id, actor=request.user, request=request,
            **self.valid(s.RevokePrivilegeInputSerializer),
        )
        return Response(s.ClinicalPrivilegeSerializer(row).data)


class ShiftTemplateListView(HrView):
    access = {
        "GET": ("hr.read", "hr.roster", "hr.write"),
        "POST": ("hr.configure", "hr.write"),
    }

    @extend_schema(responses=s.ShiftTemplateSerializer(many=True))
    def get(self, request):
        rows = ShiftTemplate.objects.filter(facility=self.facility)
        return Response(s.ShiftTemplateSerializer(rows, many=True).data)

    @extend_schema(request=s.ShiftTemplateInputSerializer, responses={201: s.ShiftTemplateSerializer})
    def post(self, request):
        row = services.save_shift_template(facility=self.facility, **self.valid(s.ShiftTemplateInputSerializer))
        return Response(s.ShiftTemplateSerializer(row).data, status=CREATED)


class DutyRosterListView(HrView):
    access = {
        "GET": ("hr.read", "hr.roster", "hr.write"),
        "POST": ("hr.roster", "hr.write"),
    }

    @extend_schema(
        parameters=[
            OpenApiParameter("roster_date", str, required=False),
            OpenApiParameter("staff_id", int, required=False),
        ],
        responses=s.DutyRosterSerializer(many=True),
    )
    def get(self, request):
        qs = DutyRoster.objects.filter(facility=self.facility).select_related("staff", "department", "shift")
        if dt := request.query_params.get("roster_date"):
            qs = qs.filter(roster_date=dt)
        if sid := request.query_params.get("staff_id"):
            qs = qs.filter(staff_id=sid)
        return Response(s.DutyRosterSerializer(qs[:200], many=True).data)

    @extend_schema(request=s.DutyRosterInputSerializer, responses={201: s.DutyRosterSerializer})
    def post(self, request):
        row = services.assign_duty_roster(facility=self.facility, **self.valid(s.DutyRosterInputSerializer))
        return Response(s.DutyRosterSerializer(row).data, status=CREATED)


class DutyRosterCancelView(HrView):
    access = {"POST": ("hr.roster", "hr.write")}

    @extend_schema(request=None, responses=s.DutyRosterSerializer)
    def post(self, request, roster_id):
        row = services.cancel_duty_roster(facility=self.facility, roster_id=roster_id)
        return Response(s.DutyRosterSerializer(row).data)


class AttendanceLogListView(HrView):
    access = {
        "GET": ("hr.read", "hr.roster", "hr.write"),
        "POST": ("hr.attendance_ingest", "hr.write"),
    }

    @extend_schema(
        parameters=[OpenApiParameter("staff_id", int, required=False)],
        responses=s.AttendanceLogSerializer(many=True),
    )
    def get(self, request):
        qs = AttendanceLog.objects.filter(facility=self.facility).select_related("staff")
        if sid := request.query_params.get("staff_id"):
            qs = qs.filter(staff_id=sid)
        return Response(s.AttendanceLogSerializer(qs[:200], many=True).data)

    @extend_schema(
        request=s.AttendanceIngestInputSerializer,
        responses={200: s.AttendanceLogSerializer, 201: s.AttendanceLogSerializer},
    )
    def post(self, request):
        row, created = services.ingest_attendance(
            facility=self.facility, **self.valid(s.AttendanceIngestInputSerializer)
        )
        return Response(
            s.AttendanceLogSerializer(row).data,
            status=CREATED if created else status.HTTP_200_OK,
        )


class PayrollConfigView(HrView):
    access = {
        "GET": ("hr.read", "hr.payroll_run", "hr.payroll_approve", "hr.configure", "hr.write"),
        "PUT": ("hr.configure", "hr.write"),
    }

    @extend_schema(responses=s.PayrollConfigSerializer)
    def get(self, request):
        cfg = PayrollConfig.objects.filter(facility=self.facility).first()
        if not cfg:
            return Response({
                "currency": "NPR",
                "ssf_base": PayrollConfig.SsfBase.BASIC,
                "ssf_employee_percent": "0.000",
                "ssf_employer_percent": "0.000",
                "tax_brackets": [],
                "allowance_components": [],
            })
        return Response(s.PayrollConfigSerializer(cfg).data)

    @extend_schema(request=s.PayrollConfigInputSerializer, responses=s.PayrollConfigSerializer)
    def put(self, request):
        cfg = services.save_payroll_config(facility=self.facility, **self.valid(s.PayrollConfigInputSerializer))
        return Response(s.PayrollConfigSerializer(cfg).data)


class PayStructureListView(HrView):
    access = {
        "GET": ("hr.read", "hr.payroll_run", "hr.write"),
        "POST": ("hr.configure", "hr.write"),
    }

    @extend_schema(responses=s.PayStructureSerializer(many=True))
    def get(self, request):
        rows = PayStructure.objects.filter(facility=self.facility).select_related("staff")
        return Response(s.PayStructureSerializer(rows, many=True).data)

    @extend_schema(request=s.PayStructureInputSerializer, responses={201: s.PayStructureSerializer})
    def post(self, request):
        row = services.save_pay_structure(facility=self.facility, **self.valid(s.PayStructureInputSerializer))
        return Response(s.PayStructureSerializer(row).data, status=CREATED)


class PayRunListView(HrView):
    access = {
        "GET": ("hr.read", "hr.payroll_run", "hr.payroll_approve", "hr.write"),
        "POST": ("hr.payroll_run", "hr.write"),
    }

    @extend_schema(responses=s.PayRunSerializer(many=True))
    def get(self, request):
        rows = PayRun.objects.filter(facility=self.facility).prefetch_related("payslips__staff")
        return Response(s.PayRunSerializer(rows, many=True).data)

    @extend_schema(request=s.PayRunInputSerializer, responses={201: s.PayRunSerializer})
    def post(self, request):
        row = services.create_payrun(
            facility=self.facility, actor=request.user, request=request, **self.valid(s.PayRunInputSerializer)
        )
        return Response(s.PayRunSerializer(row).data, status=CREATED)


class PayRunCalculateView(HrView):
    access = {"POST": ("hr.payroll_run", "hr.write")}

    @extend_schema(request=None, responses=s.PayRunSerializer)
    def post(self, request, payrun_id):
        row = services.calculate_payrun(
            facility=self.facility, payrun_id=payrun_id, actor=request.user, request=request
        )
        row = PayRun.objects.prefetch_related("payslips__staff").get(pk=row.pk)
        return Response(s.PayRunSerializer(row).data)


class PayRunApproveView(HrView):
    access = {"POST": ("hr.payroll_approve", "hr.approve")}

    @extend_schema(request=None, responses=s.PayRunSerializer)
    def post(self, request, payrun_id):
        row = services.approve_payrun(
            facility=self.facility, payrun_id=payrun_id, actor=request.user, request=request
        )
        row = PayRun.objects.prefetch_related("payslips__staff").get(pk=row.pk)
        return Response(s.PayRunSerializer(row).data)


class PayRunFinaliseView(HrView):
    access = {"POST": ("hr.payroll_approve", "hr.approve")}

    @extend_schema(request=None, responses=s.PayRunSerializer)
    def post(self, request, payrun_id):
        row = services.finalise_payrun(
            facility=self.facility, payrun_id=payrun_id, actor=request.user, request=request
        )
        row = PayRun.objects.prefetch_related("payslips__staff").get(pk=row.pk)
        return Response(s.PayRunSerializer(row).data)


class ClearanceListView(HrView):
    access = {
        "GET": ("hr.read", "hr.write"),
        "POST": ("hr.write",),
    }

    @extend_schema(responses=s.StaffClearanceSerializer(many=True))
    def get(self, request):
        rows = StaffClearance.objects.filter(facility=self.facility).select_related("staff")
        return Response(s.StaffClearanceSerializer(rows, many=True).data)

    @extend_schema(request=s.InitiateClearanceInputSerializer, responses={201: s.StaffClearanceSerializer})
    def post(self, request):
        row = services.initiate_clearance(
            facility=self.facility, actor=request.user, request=request,
            **self.valid(s.InitiateClearanceInputSerializer),
        )
        return Response(s.StaffClearanceSerializer(row).data, status=CREATED)


class ClearanceUpdateView(HrView):
    access = {"PATCH": ("hr.write",)}

    @extend_schema(request=s.UpdateClearanceInputSerializer, responses=s.StaffClearanceSerializer)
    def patch(self, request, clearance_id):
        row = services.update_clearance(
            facility=self.facility, clearance_id=clearance_id, **self.valid(s.UpdateClearanceInputSerializer)
        )
        return Response(s.StaffClearanceSerializer(row).data)


class ClearanceCompleteView(HrView):
    access = {"POST": ("hr.write", "hr.configure")}

    @extend_schema(request=None, responses=s.StaffClearanceSerializer)
    def post(self, request, clearance_id):
        row = services.complete_clearance(
            facility=self.facility, clearance_id=clearance_id, actor=request.user, request=request
        )
        return Response(s.StaffClearanceSerializer(row).data)
