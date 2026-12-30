"""Billing API: setup, patient accounts, invoices and corrections. Rules live in the services."""
from collections import Counter
from datetime import datetime

from django.db.models import Count, Max, Prefetch, Q, Sum
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from apps.charges.models import PendingCharge
from apps.core.modules import is_module_enabled
from apps.ipd.models import Admission
from apps.patients.selectors import search_patients

from . import cashdesk, invoices, pricing, selectors, serializers as s
from .models import DepositEntry, Invoice, PackageItem, Payer, Refund, ServiceItem, ServicePrice, TaxRate
from .view_base import CREATED, BillingView, invoice_response

CONFIGURE = {"POST": ("billing.configure",), "PUT": ("billing.configure",), "PATCH": ("billing.configure",)}
SEARCH = [OpenApiParameter("q", str, description="Search text")]
LIMIT = 200


# ---------------------------------------------------------------- setup

class SetupView(BillingView):
    access = CONFIGURE

    @extend_schema(operation_id="billing_setup", responses=s.BillingSetupSerializer)
    def get(self, request):
        return Response(self.show(s.BillingSetupSerializer, {
            "settings": pricing.current_settings(self.facility), "taxes": TaxRate.objects.filter(facility=self.facility),
            "payers": Payer.objects.filter(facility=self.facility)}))

    @extend_schema(operation_id="billing_setup_save", request=s.BillingSettingsSerializer, responses=s.BillingSetupSerializer)
    def put(self, request):
        """Save the rules. Bills already finalised keep the rules they were made under."""
        pricing.save_settings(**self.valid(s.BillingSettingsSerializer), **self.scope())
        return self.get(request)


class TaxListView(BillingView):
    access = CONFIGURE

    @extend_schema(request=s.TaxSerializer, responses={201: s.TaxSerializer})
    def post(self, request):
        return Response(s.TaxSerializer(pricing.add_tax(**self.valid(s.TaxSerializer), **self.scope())).data, status=CREATED)


class TaxRetireView(BillingView):
    access = CONFIGURE

    @extend_schema(request=None, responses=s.TaxSerializer)
    def post(self, request, pk):
        return Response(s.TaxSerializer(pricing.retire_tax(tax_id=pk, **self.scope())).data)


class PayerListView(BillingView):
    access = CONFIGURE

    @extend_schema(request=s.PayerSerializer, responses={201: s.PayerSerializer})
    def post(self, request):
        return Response(s.PayerSerializer(pricing.save_payer(**self.valid(s.PayerSerializer), **self.scope())).data, status=CREATED)


class PayerView(BillingView):
    access = CONFIGURE

    @extend_schema(request=s.PayerSerializer(partial=True), responses=s.PayerSerializer)
    def patch(self, request, pk):
        form = s.PayerSerializer(data=request.data, partial=True)
        form.is_valid(raise_exception=True)
        return Response(s.PayerSerializer(pricing.save_payer(payer_id=pk, **form.validated_data, **self.scope())).data)


class ServiceBase(BillingView):
    access = CONFIGURE

    def services(self, rows):
        book = pricing.PriceBook(self.facility)
        rows = list(rows.select_related("tax").prefetch_related(
            Prefetch("package_items", queryset=PackageItem.objects.select_related("service"))))
        for row in rows:
            row.price = book.price(row)
        return rows

    def service_response(self, pk, code=200):
        return Response(s.ServiceSerializer(self.services(ServiceItem.objects.filter(pk=pk))[0]).data, status=code)


class ServiceListView(ServiceBase):
    @extend_schema(parameters=SEARCH, responses=s.ServiceSerializer(many=True))
    def get(self, request):
        rows, text = ServiceItem.objects.filter(facility=self.facility), request.GET.get("q", "").strip()
        if text:
            rows = rows.filter(Q(name__icontains=text) | Q(code__icontains=text))
        return Response(s.ServiceSerializer(self.services(rows[:LIMIT]), many=True).data)

    @extend_schema(request=s.ServiceInput, responses={201: s.ServiceSerializer})
    def post(self, request):
        return self.service_response(pricing.save_service(**self.valid(s.ServiceInput), **self.scope()).pk, CREATED)


class ServiceView(ServiceBase):
    @extend_schema(request=s.ServiceInput(partial=True), responses=s.ServiceSerializer)
    def patch(self, request, pk):
        form = s.ServiceInput(data=request.data, partial=True)
        form.is_valid(raise_exception=True)
        return self.service_response(pricing.save_service(service_id=pk, **form.validated_data, **self.scope()).pk)


class PriceView(BillingView):
    access = CONFIGURE

    def rows(self, pk):
        return ServicePrice.objects.filter(facility=self.facility, service_id=pk).select_related("payer", "created_by__staff_profile")

    @extend_schema(responses=s.PriceSerializer(many=True))
    def get(self, request, pk):
        ServiceItem.objects.get(pk=pk, facility=self.facility)
        return Response(s.PriceSerializer(self.rows(pk), many=True).data)

    @extend_schema(request=s.PriceSerializer, responses={201: s.PriceSerializer(many=True)})
    def post(self, request, pk):
        """Add a price from a date on. An empty amount ends the price."""
        ServiceItem.objects.get(pk=pk, facility=self.facility)
        pricing.set_price(service_id=pk, **self.valid(s.PriceSerializer), **self.scope())
        return Response(s.PriceSerializer(self.rows(pk), many=True).data, status=CREATED)


class PackageView(ServiceBase):
    @extend_schema(request=s.PackageInput, responses=s.ServiceSerializer)
    def put(self, request, pk):
        ServiceItem.objects.get(pk=pk, facility=self.facility)
        return self.service_response(pricing.set_package(service_id=pk, **self.valid(s.PackageInput), **self.scope()).pk)


class UnpricedView(BillingView):
    @extend_schema(responses=s.UnpricedSerializer(many=True))
    def get(self, request):
        """Codes on waiting charges that have no price or no tax decision yet. No patient data."""
        book, found, counts = pricing.PriceBook(self.facility), {}, Counter()
        for charge in PendingCharge.objects.filter(facility=self.facility, status=PendingCharge.Status.PENDING).order_by("occurred_at").iterator():
            problem = book.quote(charge).problem
            if problem:
                counts[charge.service_code] += 1
                found[charge.service_code] = {
                    "code": charge.service_code, "description": charge.description, "source_module": charge.source_module,
                    "has_price": charge.unit_price is not None, "problem": problem}
        return Response(s.UnpricedSerializer([{**row, "waiting": counts[code]} for code, row in found.items()], many=True).data)


# ---------------------------------------------------------------- patient accounts

class AccountListView(BillingView):
    @extend_schema(parameters=SEARCH, responses=s.AccountRowSerializer(many=True))
    def get(self, request):
        """Patients with something to bill or collect; with `q`, any patient by UHID, phone or name."""
        text, facility = request.GET.get("q", "").strip(), self.facility
        waiting = self.seen(PendingCharge.objects.filter(status=PendingCharge.Status.PENDING))
        drafts = self.seen(Invoice.objects.filter(status=Invoice.Status.DRAFT))
        owing = selectors.receivables(facility).filter(selectors.visible_patients(request, facility, self.codes()))
        if text:
            ids = list(search_patients(text, facility=facility)[0].values_list("pk", flat=True)[:50])
        else:
            latest = dict(waiting.order_by().values("patient_id").annotate(x=Max("occurred_at")).values_list("patient_id", "x"))
            for rows, field in ((drafts, "created_at"), (owing, "finalised_at")):
                for pk, when in rows.order_by().values_list("patient_id", field):
                    latest[pk] = max(latest.get(pk, when), when)
            ids = sorted(latest, key=latest.get, reverse=True)[:LIMIT]
        counts = {name: Counter(dict(rows.filter(patient_id__in=ids).order_by().values_list("patient_id").annotate(Count("pk"))))
                  for name, rows in (("waiting", waiting), ("drafts", drafts))}
        due = Counter()
        for pk, balance in owing.filter(patient_id__in=ids).values_list("patient_id", "balance"):
            due[pk] += balance
        held = dict(DepositEntry.objects.filter(facility=facility, patient_id__in=ids).order_by().values_list("patient_id").annotate(Sum("amount")))
        patients = {row.pk: row for row in self.patients().filter(pk__in=ids)}
        return Response(s.AccountRowSerializer([{
            "patient": patients[pk], "waiting": counts["waiting"][pk], "drafts": counts["drafts"][pk], "due": due[pk] or 0,
            "deposit": held.get(pk, 0)} for pk in ids if pk in patients], many=True).data)


class AccountView(BillingView):
    @extend_schema(responses=s.AccountSerializer)
    def get(self, request, patient_id):
        """Everything about one patient's money: waiting charges per stay, bills, deposit, refunds."""
        patient, facility, book = self.patient(patient_id), self.facility, pricing.PriceBook(self.facility)
        groups, rows = selectors.grouped_charges(facility, [patient.pk]), []
        stays = {row.pk: row for row in Admission.objects.filter(facility=facility, patient=patient).exclude(status="cancelled")
                 .select_related("encounter").order_by("-admitted_at")}
        # A patient in bed is always shown, so that an interim bill can collect the bed days.
        in_bed = [pk for pk, row in stays.items() if row.status == Admission.Status.ADMITTED]
        for key in [None, *stays]:
            charges = groups.get((patient.pk, key), [])
            if not charges and key not in in_bed:
                continue
            for charge in charges:
                quote = book.quote(charge)
                charge.price, charge.problem = quote.unit_price, quote.problem
                line = getattr(charge, "invoice_line", None)
                charge.draft_id = line.invoice_id if line else None
            rows.append({"admission": stays.get(key), "charges": charges, "unpriced": sum(bool(charge.problem) for charge in charges),
                         "total": book.lines(charges)[1]["total"]})
        self.viewed("billing.account.viewed", patient, kind="patient")
        return Response(self.show(s.AccountSerializer, {
            "patient": patient, "is_set_up": book.settings is not None, "deposits_on": is_module_enabled(facility, "deposits"),
            "deposit": selectors.deposit_balance(facility, patient.pk), "deposit_available": selectors.deposit_available(facility, patient.pk),
            "groups": rows, "invoices": self.invoice_rows(Invoice.objects.filter(patient=patient)).order_by("-created_at")[:LIMIT],
            "cancelled_after_billing": PendingCharge.objects.filter(
                facility=facility, patient=patient, source_cancelled_at__isnull=False, invoice_line__credits__isnull=True,
                invoice_line__isnull=False).select_related("invoice_line"),
            "refunds": self.refund_rows().filter(patient=patient)[:50]}))


class DeskChargeView(BillingView):
    access = {"POST": ("billing.write",)}

    @extend_schema(request=s.DeskChargeInput, responses={201: None})
    def post(self, request, patient_id):
        """Add something no module recorded. Needs an Idempotency-Key header."""
        invoices.add_charge(patient_id=self.patient(patient_id).pk, key=self.key(), **self.valid(s.DeskChargeInput), **self.scope())
        return Response(status=CREATED)


class WaiveChargeView(BillingView):
    access = {"POST": ("billing.approve",)}

    @extend_schema(request=s.BillingReasonInput, responses={204: None})
    def post(self, request, pk):
        """Decide not to bill a waiting charge."""
        invoices.waive_charge(charge_id=self.one(PendingCharge, pk).pk, **self.valid(s.BillingReasonInput), **self.scope())
        return Response(status=204)


class DraftView(BillingView):
    access = {"POST": ("billing.write",)}

    @extend_schema(request=s.DraftInput, responses={201: s.InvoiceSerializer})
    def post(self, request, patient_id):
        invoice = invoices.create_draft(patient_id=self.patient(patient_id).pk, **self.valid(s.DraftInput), **self.scope())
        return invoice_response(self, invoice.pk, code=CREATED)


class FolioListView(BillingView):
    @extend_schema(responses=s.FolioSerializer(many=True))
    def get(self, request):
        """Inpatients, and those who left but have no gate pass yet, with their running cost.
        Those below the low-deposit level come first."""
        rows = self.seen(Admission.objects.filter(Q(status="admitted") | Q(status="discharged", gate_pass__isnull=True)).exclude(
            discharge__kind="absconded")).select_related("patient", "encounter", "facility", "charge_rule").order_by("admitted_at")[:LIMIT]
        found = selectors.folios(self.facility, rows)
        return Response(s.FolioSerializer(sorted(found, key=lambda row: not row["is_low"]), many=True).data)


# ---------------------------------------------------------------- invoices

class InvoiceListView(BillingView):
    @extend_schema(parameters=[
        *SEARCH, OpenApiParameter("status", str, enum=["draft", "unpaid", "finalised"]), OpenApiParameter("from", str), OpenApiParameter("to", str),
    ], responses=s.InvoiceRowSerializer(many=True))
    def get(self, request):
        """Newest first, at most 200. `q` is an invoice number, UHID or patient name."""
        rows, text = self.invoice_rows(Invoice.objects.all()), request.GET.get("q", "").strip()
        wanted = request.GET.get("status", "")
        if wanted == "unpaid":
            rows = rows.filter(status=Invoice.Status.FINALISED, balance__gt=0)
        elif wanted:
            rows = rows.filter(status=wanted)
        for name, lookup in (("from", "created_at__date__gte"), ("to", "created_at__date__lte")):
            if value := request.GET.get(name):
                try:
                    rows = rows.filter(**{lookup: datetime.strptime(value, "%Y-%m-%d").date()})
                except ValueError:
                    return Response({"detail": "Enter dates as 2026-01-31."}, status=400)
        if text:
            rows = rows.filter(Q(number__icontains=text) | Q(patient__uhid__iexact=text) | Q(patient__name__icontains=text))
        return Response(s.InvoiceRowSerializer(rows.order_by("-created_at")[:LIMIT], many=True).data)


class InvoiceView(BillingView):
    access = {"PATCH": ("billing.write",), "DELETE": ("billing.write",)}

    @extend_schema(responses=s.InvoiceSerializer)
    def get(self, request, pk):
        response = invoice_response(self, pk)
        self.viewed("billing.invoice.viewed", self.one(Invoice, pk), kind="invoice")
        return response

    @extend_schema(request=s.DraftChangeInput, responses=s.InvoiceSerializer)
    def patch(self, request, pk):
        invoices.update_draft(invoice_id=self.one(Invoice, pk).pk, **self.valid(s.DraftChangeInput), **self.scope())
        return invoice_response(self, pk)

    @extend_schema(responses={204: None})
    def delete(self, request, pk):
        """Discard a draft. Its charges wait again."""
        invoices.discard_draft(invoice_id=self.one(Invoice, pk).pk, **self.scope())
        return Response(status=204)


class InvoiceActionView(BillingView):
    """One POST that changes an invoice and returns it."""

    http_method_names = ["post", "options"]
    code = 200

    def act(self, pk, action, serializer, **extra):
        data = dict(self.valid(serializer))
        action(invoice_id=self.one(Invoice, pk).pk, **data, **extra, **self.scope())
        return invoice_response(self, pk, code=self.code)


class DiscountView(InvoiceActionView):
    access = {"POST": ("billing.write",)}

    @extend_schema(request=s.DiscountInput, responses=s.InvoiceSerializer)
    def post(self, request, pk):
        return self.act(pk, invoices.set_discount, s.DiscountInput)


class DiscountDecisionView(InvoiceActionView):
    access = {"POST": ("billing.approve",)}

    @extend_schema(request=s.DiscountDecisionInput, responses=s.InvoiceSerializer)
    def post(self, request, pk):
        return self.act(pk, invoices.decide_discount, s.DiscountDecisionInput)


class FinaliseView(InvoiceActionView):
    access = {"POST": ("billing.write",)}

    @extend_schema(request=s.VersionInput, responses=s.InvoiceSerializer)
    def post(self, request, pk):
        return self.act(pk, invoices.finalise, s.VersionInput)


class CreditNoteView(InvoiceActionView):
    access = {"POST": ("billing.credit_note",)}
    code = CREATED

    @extend_schema(request=s.CreditNoteInput, responses={201: s.InvoiceSerializer})
    def post(self, request, pk):
        data = dict(self.valid(s.CreditNoteInput))
        lines = data.pop("lines", None)
        invoices.issue_credit_note(
            invoice_id=self.one(Invoice, pk).pk, quantities=None if lines is None else {row["line_id"]: row["quantity"] for row in lines},
            **data, **self.scope())
        return invoice_response(self, pk, code=CREATED)


class CreditApprovalView(InvoiceActionView):
    access = {"POST": ("billing.approve",)}
    code = CREATED

    @extend_schema(request=s.CreditApprovalInput, responses={201: s.InvoiceSerializer})
    def post(self, request, pk):
        """Agree that part of the bill is paid later, by the patient or a payer."""
        return self.act(pk, invoices.approve_credit, s.CreditApprovalInput)


# ---------------------------------------------------------------- approvals

class ApprovalsView(BillingView):
    access = {"GET": ("billing.approve", "deposits.approve")}

    @extend_schema(responses=s.ApprovalsSerializer)
    def get(self, request):
        settings = pricing.current_settings(self.facility)
        drafts = self.invoice_rows(Invoice.objects.filter(status=Invoice.Status.DRAFT, discount__gt=0, discount_approved_by__isnull=True))
        return Response(self.show(s.ApprovalsSerializer, {
            "discounts": [row for row in drafts if invoices.discount_needs_approval(row, settings)],
            "refunds": self.refund_rows().filter(status=Refund.Status.REQUESTED)}))


class RefundDecisionView(BillingView):
    access = {"POST": ("billing.approve", "deposits.approve")}

    @extend_schema(request=s.RefundDecisionInput, responses=s.RefundSerializer)
    def post(self, request, pk):
        refund = self.one(Refund, pk)
        if not self.may("billing.approve" if refund.invoice_id else "deposits.approve"):
            raise PermissionDenied("You cannot approve this kind of refund.")
        cashdesk.decide_refund(refund_id=refund.pk, **self.valid(s.RefundDecisionInput), **self.scope())
        return Response(self.show(s.RefundSerializer, self.refund_rows().get(pk=pk)))
