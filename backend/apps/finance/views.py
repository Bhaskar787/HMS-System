from datetime import date

from django.core.exceptions import ObjectDoesNotExist
from django.db import IntegrityError
from django.http import HttpResponse
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response

from apps.billing.models import Receipt
from apps.claims.models import RemittanceAdvice
from apps.core.models import Department
from apps.core.modules import is_module_enabled
from apps.emergency.views import EmergencyView, _any_of
from apps.identity.models import PractitionerProfile
from apps.identity.permissions import require_module

from . import selectors, serializers as s, services
from .models import (
    Account,
    BankStatementLine,
    DoctorPayoutStatement,
    DoctorShareRule,
    FiscalPeriod,
    JournalEntry,
    PostingRule,
)


def _parse_date(raw: str | None, default: date | None, label: str) -> date | None:
    if not raw:
        return default
    try:
        return date.fromisoformat(raw)
    except ValueError as exc:
        raise ValidationError({label: "Enter a valid YYYY-MM-DD date."}) from exc


class FinanceView(EmergencyView):
    default_access: tuple = ("finance.read",)

    def codes(self):
        return self.access.get(self.request.method) or self.default_access

    def get_permissions(self):
        return [require_module("finance")(), _any_of(*self.codes())()]

    def handle_exception(self, exc):
        if isinstance(exc, services.FinanceConflict):
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        if isinstance(exc, services.FinanceError):
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        if isinstance(exc, IntegrityError):
            return Response(
                {"detail": "A finance record with that code or reference already exists."},
                status=status.HTTP_409_CONFLICT,
            )
        if isinstance(exc, ObjectDoesNotExist):
            exc = NotFound("Not found.")
        return super().handle_exception(exc)

    def show(self, serializer_cls, data, **kwargs):
        return serializer_cls(data, context={"user_id": self.request.user.pk}, **kwargs).data


class FinanceOptionsView(FinanceView):
    @extend_schema(responses=s.FinanceOptionsSerializer)
    def get(self, request):
        practitioners = [
            {"id": p.pk, "name": p.staff.full_name, "department_id": p.staff.department_id}
            for p in PractitionerProfile.objects.filter(staff__facility=self.facility).select_related("staff").order_by("staff__full_name")
        ]
        departments = [
            {"id": d.pk, "code": d.code, "name": d.name}
            for d in Department.objects.filter(facility=self.facility, is_active=True).order_by("name")
        ]
        receipts = (
            [
                {"id": str(r.pk), "number": r.number, "amount": str(r.amount), "date": r.created_at.date().isoformat()}
                for r in Receipt.objects.filter(facility=self.facility).order_by("-created_at")[:50]
            ]
            if is_module_enabled(self.facility, "billing")
            else []
        )
        remittances = (
            [
                {"id": str(r.pk), "number": r.advice_number, "amount": str(r.net_received), "date": r.received_date.isoformat()}
                for r in RemittanceAdvice.objects.filter(facility=self.facility).order_by("-received_date")[:50]
            ]
            if is_module_enabled(self.facility, "claims")
            else []
        )
        return Response(
            {
                "practitioners": practitioners,
                "departments": departments,
                "receipts": receipts,
                "remittances": remittances,
            }
        )


class AccountListView(FinanceView):
    access = {"GET": ("finance.read", "finance.configure"), "POST": ("finance.configure", "finance.write")}

    @extend_schema(responses=s.LedgerAccountSerializer(many=True))
    def get(self, request):
        rows = Account.objects.filter(facility=self.facility).select_related("parent")
        return Response(s.LedgerAccountSerializer(rows, many=True).data)

    @extend_schema(request=s.AccountInputSerializer, responses={201: s.LedgerAccountSerializer})
    def post(self, request):
        data = self.valid(s.AccountInputSerializer)
        row = services.save_account(**data, **self.scope())
        return Response(s.LedgerAccountSerializer(row).data, status=status.HTTP_201_CREATED)


class AccountDetailView(FinanceView):
    access = {"PATCH": ("finance.configure", "finance.write")}
    http_method_names = ["patch", "options"]

    @extend_schema(request=s.AccountInputSerializer, responses=s.LedgerAccountSerializer)
    def patch(self, request, pk):
        existing = Account.objects.filter(pk=pk, facility=self.facility).first()
        if existing is None:
            raise NotFound("Account not found.")
        ser = s.AccountInputSerializer(data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        row = services.save_account(
            account_id=pk,
            code=d.get("code", existing.code),
            name=d.get("name", existing.name),
            account_type=d.get("account_type", existing.account_type),
            parent_id=d.get("parent_id", existing.parent_id),
            is_active=d.get("is_active", existing.is_active),
            **self.scope(),
        )
        return Response(s.LedgerAccountSerializer(row).data)


class FiscalPeriodListView(FinanceView):
    access = {"GET": ("finance.read", "finance.configure"), "POST": ("finance.configure", "finance.write")}

    @extend_schema(responses=s.FiscalPeriodSerializer(many=True))
    def get(self, request):
        rows = FiscalPeriod.objects.filter(facility=self.facility)
        return Response(s.FiscalPeriodSerializer(rows, many=True).data)

    @extend_schema(request=s.FiscalPeriodCreateSerializer, responses={201: s.FiscalPeriodSerializer})
    def post(self, request):
        data = self.valid(s.FiscalPeriodCreateSerializer)
        row = services.create_fiscal_period(**data, **self.scope())
        return Response(s.FiscalPeriodSerializer(row).data, status=status.HTTP_201_CREATED)


class FiscalPeriodCloseView(FinanceView):
    access = {"POST": ("finance.close_period", "finance.write")}

    @extend_schema(request=None, responses=s.FiscalPeriodSerializer)
    def post(self, request, pk):
        row = services.close_fiscal_period(period_id=pk, **self.scope())
        return Response(s.FiscalPeriodSerializer(row).data)


class PostingRuleListView(FinanceView):
    access = {"GET": ("finance.read", "finance.configure"), "POST": ("finance.configure", "finance.write")}

    @extend_schema(responses=s.PostingRuleSerializer(many=True))
    def get(self, request):
        rows = PostingRule.objects.filter(facility=self.facility).select_related("debit_account", "credit_account")
        return Response(s.PostingRuleSerializer(rows, many=True).data)

    @extend_schema(request=s.PostingRuleInputSerializer, responses={201: s.PostingRuleSerializer})
    def post(self, request):
        data = self.valid(s.PostingRuleInputSerializer)
        row = services.save_posting_rule(**data, **self.scope())
        fresh = PostingRule.objects.select_related("debit_account", "credit_account").get(pk=row.pk)
        return Response(s.PostingRuleSerializer(fresh).data, status=status.HTTP_201_CREATED)


class JournalListView(FinanceView):
    access = {"GET": ("finance.read",), "POST": ("finance.write",)}

    @extend_schema(
        parameters=[OpenApiParameter("status", OpenApiTypes.STR, required=False)],
        responses=s.JournalEntrySerializer(many=True),
    )
    def get(self, request):
        rows = JournalEntry.objects.filter(facility=self.facility).select_related("period").prefetch_related("lines__account")
        if st := request.query_params.get("status"):
            rows = rows.filter(status=st)
        return Response(s.JournalEntrySerializer(rows[:100], many=True).data)

    @extend_schema(request=s.JournalEntryCreateSerializer, responses={201: s.JournalEntrySerializer})
    def post(self, request):
        data = self.valid(s.JournalEntryCreateSerializer)
        row = services.create_journal_entry(**data, **self.scope())
        fresh = JournalEntry.objects.select_related("period").prefetch_related("lines__account").get(pk=row.pk)
        return Response(s.JournalEntrySerializer(fresh).data, status=status.HTTP_201_CREATED)


class JournalPostView(FinanceView):
    access = {"POST": ("finance.write",)}

    @extend_schema(request=None, responses=s.JournalEntrySerializer)
    def post(self, request, pk):
        row = services.post_journal_entry(entry_id=pk, **self.scope())
        fresh = JournalEntry.objects.select_related("period").prefetch_related("lines__account").get(pk=row.pk)
        return Response(s.JournalEntrySerializer(fresh).data)


class JournalReverseView(FinanceView):
    access = {"POST": ("finance.write",)}

    @extend_schema(request=s.JournalReverseSerializer, responses={201: s.JournalEntrySerializer})
    def post(self, request, pk):
        data = self.valid(s.JournalReverseSerializer)
        row = services.reverse_journal_entry(entry_id=pk, **data, **self.scope())
        fresh = JournalEntry.objects.select_related("period").prefetch_related("lines__account").get(pk=row.pk)
        return Response(s.JournalEntrySerializer(fresh).data, status=status.HTTP_201_CREATED)


class LedgerSyncView(FinanceView):
    access = {"POST": ("finance.write",)}

    @extend_schema(request=s.LedgerSyncInputSerializer, responses=s.LedgerSyncResultSerializer)
    def post(self, request):
        data = self.valid(s.LedgerSyncInputSerializer)
        result = services.sync_ledger(**data, **self.scope())
        return Response(result)


class BankStatementListView(FinanceView):
    access = {"GET": ("finance.read",), "POST": ("finance.write",)}

    @extend_schema(responses=s.BankStatementLineSerializer(many=True))
    def get(self, request):
        rows = BankStatementLine.objects.filter(facility=self.facility).select_related(
            "account", "matched_receipt", "matched_remittance", "matched_journal"
        )
        return Response(s.BankStatementLineSerializer(rows[:150], many=True).data)

    @extend_schema(request=s.BankStatementLineCreateSerializer, responses={201: s.BankStatementLineSerializer})
    def post(self, request):
        data = self.valid(s.BankStatementLineCreateSerializer)
        row = services.create_bank_statement_line(**data, **self.scope())
        fresh = BankStatementLine.objects.select_related(
            "account", "matched_receipt", "matched_remittance", "matched_journal"
        ).get(pk=row.pk)
        return Response(s.BankStatementLineSerializer(fresh).data, status=status.HTTP_201_CREATED)


class BankStatementMatchView(FinanceView):
    access = {"POST": ("finance.write",)}

    @extend_schema(request=s.BankMatchInputSerializer, responses=s.BankStatementLineSerializer)
    def post(self, request, pk):
        data = self.valid(s.BankMatchInputSerializer)
        row = services.reconcile_bank_line(line_id=pk, **data, **self.scope())
        fresh = BankStatementLine.objects.select_related(
            "account", "matched_receipt", "matched_remittance", "matched_journal"
        ).get(pk=row.pk)
        return Response(s.BankStatementLineSerializer(fresh).data)


class TrialBalanceView(FinanceView):
    @extend_schema(
        parameters=[
            OpenApiParameter("as_of_date", OpenApiTypes.DATE, required=False),
            OpenApiParameter("period_id", OpenApiTypes.UUID, required=False),
        ],
        responses=s.TrialBalanceSerializer,
    )
    def get(self, request):
        as_of = _parse_date(request.query_params.get("as_of_date"), None, "as_of_date")
        period_id = request.query_params.get("period_id") or None
        return Response(selectors.trial_balance(self.facility, as_of_date=as_of, period_id=period_id))


class ProfitAndLossView(FinanceView):
    @extend_schema(
        parameters=[
            OpenApiParameter("date_from", OpenApiTypes.DATE, required=False),
            OpenApiParameter("date_to", OpenApiTypes.DATE, required=False),
        ],
        responses=s.ProfitAndLossSerializer,
    )
    def get(self, request):
        today = timezone.localdate()
        start = _parse_date(request.query_params.get("date_from"), today.replace(day=1), "date_from")
        end = _parse_date(request.query_params.get("date_to"), today, "date_to")
        if end < start:
            raise ValidationError({"date_to": "End date cannot be before start date."})
        return Response(selectors.profit_and_loss(self.facility, start, end))


class BalanceSheetView(FinanceView):
    @extend_schema(
        parameters=[OpenApiParameter("as_of_date", OpenApiTypes.DATE, required=False)],
        responses=s.BalanceSheetSerializer,
    )
    def get(self, request):
        as_of = _parse_date(request.query_params.get("as_of_date"), timezone.localdate(), "as_of_date")
        return Response(selectors.balance_sheet(self.facility, as_of_date=as_of))


class GlExportView(FinanceView):
    def perform_content_negotiation(self, request, force=False):
        return (self.get_renderers()[0], self.get_renderers()[0].media_type)

    @extend_schema(
        parameters=[
            OpenApiParameter("date_from", OpenApiTypes.DATE, required=False),
            OpenApiParameter("date_to", OpenApiTypes.DATE, required=False),
            OpenApiParameter("format", OpenApiTypes.STR, required=False, enum=["json", "csv"]),
        ],
        responses=s.GlExportRowSerializer(many=True),
    )
    def get(self, request):
        start = _parse_date(request.query_params.get("date_from"), None, "date_from")
        end = _parse_date(request.query_params.get("date_to"), None, "date_to")
        if start and end and end < start:
            raise ValidationError({"date_to": "End date cannot be before start date."})
        rows = selectors.gl_export_rows(self.facility, date_from=start, date_to=end)
        fmt = request.query_params.get("format", "json").lower()
        if fmt == "csv":
            csv_text = selectors.gl_export_csv(rows)
            resp = HttpResponse(csv_text, content_type="text/csv; charset=utf-8")
            resp["Content-Disposition"] = 'attachment; filename="general-ledger.csv"'
            return resp
        if fmt == "json":
            return Response(rows)
        raise ValidationError({"format": "Select json or csv."})


class DoctorShareRuleListView(FinanceView):
    access = {"GET": ("finance.read", "finance.configure"), "POST": ("finance.configure", "finance.write")}

    @extend_schema(responses=s.DoctorShareRuleSerializer(many=True))
    def get(self, request):
        rows = DoctorShareRule.objects.filter(facility=self.facility).select_related("practitioner__staff", "department")
        return Response(s.DoctorShareRuleSerializer(rows, many=True).data)

    @extend_schema(request=s.DoctorShareRuleInputSerializer, responses={201: s.DoctorShareRuleSerializer})
    def post(self, request):
        data = self.valid(s.DoctorShareRuleInputSerializer)
        row = services.save_doctor_share_rule(**data, **self.scope())
        fresh = DoctorShareRule.objects.select_related("practitioner__staff", "department").get(pk=row.pk)
        return Response(s.DoctorShareRuleSerializer(fresh).data, status=status.HTTP_201_CREATED)


class DoctorPayoutListView(FinanceView):
    access = {"GET": ("finance.read",), "POST": ("finance.write",)}

    @extend_schema(responses=s.DoctorPayoutStatementSerializer(many=True))
    def get(self, request):
        rows = (
            DoctorPayoutStatement.objects.filter(facility=self.facility)
            .select_related("practitioner__staff", "journal_entry")
            .prefetch_related("lines__invoice", "lines__invoice_line")
        )
        return Response(self.show(s.DoctorPayoutStatementSerializer, rows[:100], many=True))

    @extend_schema(request=s.DoctorPayoutGenerateSerializer, responses={201: s.DoctorPayoutStatementSerializer})
    def post(self, request):
        data = self.valid(s.DoctorPayoutGenerateSerializer)
        row = services.generate_doctor_payout(**data, **self.scope())
        fresh = (
            DoctorPayoutStatement.objects.select_related("practitioner__staff", "journal_entry")
            .prefetch_related("lines__invoice", "lines__invoice_line")
            .get(pk=row.pk)
        )
        return Response(self.show(s.DoctorPayoutStatementSerializer, fresh), status=status.HTTP_201_CREATED)


class DoctorPayoutApproveView(FinanceView):
    access = {"POST": ("finance.approve_payout", "finance.approve")}

    @extend_schema(request=s.DoctorPayoutApproveSerializer, responses=s.DoctorPayoutStatementSerializer)
    def post(self, request, pk):
        data = self.valid(s.DoctorPayoutApproveSerializer)
        row = services.approve_doctor_payout(statement_id=pk, **data, **self.scope())
        fresh = (
            DoctorPayoutStatement.objects.select_related("practitioner__staff", "journal_entry")
            .prefetch_related("lines__invoice", "lines__invoice_line")
            .get(pk=row.pk)
        )
        return Response(self.show(s.DoctorPayoutStatementSerializer, fresh))
