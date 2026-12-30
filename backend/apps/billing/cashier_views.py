"""Cashier and deposit API: shifts, money in, money out."""
from drf_spectacular.utils import extend_schema
from rest_framework.exceptions import NotFound
from rest_framework.response import Response

from . import cashdesk, selectors, serializers as s
from .gateways import GATEWAYS
from .models import CashierShift, DepositEntry, Invoice, Receipt, Refund
from .view_base import CREATED, BillingView, invoice_response

WRITE = {"POST": ("cashier.write",)}


class CashierView(BillingView):
    modules = ("cashier",)
    default_access = ("cashier.read",)

    def shifts(self):
        """Your own shifts and cash handed to you; every shift with the oversee permission."""
        rows = CashierShift.objects.filter(facility=self.facility).select_related(
            "cashier__staff_profile", "closed_by__staff_profile", "handed_to__staff_profile", "acceptance__created_by__staff_profile")
        if self.may("cashier.oversee"):
            return rows
        return rows.filter(cashier=self.request.user) | rows.filter(handed_to=self.request.user)

    def receipts(self, rows):
        return rows.select_related("patient", "invoice", "payer", "created_by__staff_profile").prefetch_related("tenders")

    def shift_data(self, pk):
        shift = self.shifts().filter(pk=pk).first()
        if shift is None:
            raise NotFound("Shift not found.")
        totals = selectors.shift_totals(shift)
        shift.cash_in, shift.cash_out, shift.methods = totals["cash_in"], totals["cash_out"], totals["methods"]
        shift.drawer_cash = totals["expected_cash"]
        # An overseer without access to a patient still sees the amounts of the shift they check.
        return self.show(s.ShiftDetailSerializer, _WithReceipts(shift, self.receipts(Receipt.objects.filter(shift=shift))))

    def paid(self, receipt, created):
        row = self.receipts(Receipt.objects.filter(pk=receipt.pk)).get()
        return Response(s.ReceiptSerializer(row).data, status=CREATED if created else 200)


class _WithReceipts:
    """The shift, with a chosen list in place of its reverse relation."""

    def __init__(self, shift, receipts):
        self._shift, self.receipts = shift, receipts

    def __getattr__(self, name):
        return getattr(self._shift, name)


# ---------------------------------------------------------------- shifts

class MyShiftView(CashierView):
    access = {**WRITE, "GET": ("cashier.write",)}

    def current(self, code=200):
        shift = CashierShift.objects.filter(facility=self.facility, cashier=self.request.user, status="open").first()
        people = selectors.handover_people(self.facility).exclude(pk=self.request.user.pk)
        return Response({"shift": self.shift_data(shift.pk) if shift else None,
                         "people": [{"id": row.pk, "name": s.person(row)} for row in people]}, status=code)

    @extend_schema(responses=s.MyShiftSerializer)
    def get(self, request):
        return self.current()

    @extend_schema(request=s.OpenShiftInput, responses={201: s.MyShiftSerializer})
    def post(self, request):
        cashdesk.open_shift(**self.valid(s.OpenShiftInput), **self.scope())
        return self.current(CREATED)


class ShiftListView(CashierView):
    @extend_schema(responses=s.ShiftSerializer(many=True))
    def get(self, request):
        return Response(self.show(s.ShiftSerializer, self.shifts().order_by("-opened_at")[:100], many=True))


class ShiftView(CashierView):
    @extend_schema(responses=s.ShiftDetailSerializer)
    def get(self, request, pk):
        return Response(self.shift_data(pk))


class CloseShiftView(CashierView):
    access = {"POST": ("cashier.write", "cashier.oversee")}

    @extend_schema(request=s.CloseShiftInput, responses=s.ShiftDetailSerializer)
    def post(self, request, pk):
        self.shift_data(pk)
        cashdesk.close_shift(shift_id=pk, can_oversee=self.may("cashier.oversee"), **self.valid(s.CloseShiftInput), **self.scope())
        return Response(self.shift_data(pk))


class AcceptShiftView(CashierView):
    access = {"POST": ("cashier.write", "cashier.oversee")}

    @extend_schema(request=s.AcceptInput, responses=s.ShiftDetailSerializer)
    def post(self, request, pk):
        self.shift_data(pk)
        cashdesk.accept_handover(shift_id=pk, **self.valid(s.AcceptInput), **self.scope())
        return Response(self.shift_data(pk))


# ---------------------------------------------------------------- money

class PaymentView(CashierView):
    modules = ("billing", "cashier")
    access = WRITE

    @extend_schema(request=s.PaymentInput, responses={200: s.ReceiptSerializer, 201: s.ReceiptSerializer})
    def post(self, request, pk):
        """Take a payment. Needs an Idempotency-Key header; repeating the request returns the
        first receipt with status 200."""
        return self.paid(*cashdesk.take_payment(
            invoice_id=self.one(Invoice, pk).pk, key=self.key(), **self.valid(s.PaymentInput), **self.scope()))


class InvoiceRefundView(CashierView):
    modules = ("billing", "cashier")
    access = WRITE

    @extend_schema(request=s.RefundInput, responses={201: s.InvoiceSerializer})
    def post(self, request, pk):
        cashdesk.request_refund(invoice_id=self.one(Invoice, pk).pk, **self.valid(s.RefundInput), **self.scope())
        return invoice_response(self, pk, code=CREATED)


class RefundListView(CashierView):
    @extend_schema(responses=s.RefundSerializer(many=True))
    def get(self, request):
        """Refunds waiting for approval or payment, oldest first."""
        rows = self.refund_rows().filter(status__in=Refund.OPEN)
        return Response(self.show(s.RefundSerializer, rows.order_by("created_at")[:200], many=True))


class RefundPayView(CashierView):
    access = WRITE

    @extend_schema(request=s.TendersInput, responses={200: s.ReceiptSerializer, 201: s.ReceiptSerializer})
    def post(self, request, pk):
        """Pay an approved refund from your shift. Needs an Idempotency-Key header."""
        return self.paid(*cashdesk.pay_refund(refund_id=self.one(Refund, pk).pk, key=self.key(), **self.valid(s.TendersInput), **self.scope()))


class RefundWithdrawView(CashierView):
    access = WRITE

    @extend_schema(request=None, responses=s.RefundSerializer)
    def post(self, request, pk):
        cashdesk.withdraw_refund(refund_id=self.one(Refund, pk).pk, **self.scope())
        return Response(self.show(s.RefundSerializer, self.refund_rows().get(pk=pk)))


class ReceiptView(CashierView):
    @extend_schema(responses=s.ReceiptSerializer)
    def get(self, request, pk):
        row = self.receipts(self.seen(Receipt.objects.all())).filter(pk=pk).first()
        if row is None:
            raise NotFound("Receipt not found.")
        self.viewed("cashier.receipt.viewed", row, kind="receipt")
        return Response(s.ReceiptSerializer(row).data)


class GatewayListView(CashierView):
    @extend_schema(responses=s.GatewaySerializer(many=True))
    def get(self, request):
        """Online payment providers. None is connected."""
        return Response(s.GatewaySerializer(GATEWAYS.values(), many=True).data)


# ---------------------------------------------------------------- deposits

class DepositAccountView(CashierView):
    modules = ("deposits", "cashier")
    default_access = ("deposits.read",)
    access = {"POST": ("deposits.write",)}

    @extend_schema(responses=s.DepositAccountSerializer)
    def get(self, request, patient_id):
        patient = self.patient(patient_id)
        return Response(self.show(s.DepositAccountSerializer, {
            "patient": patient, "balance": selectors.deposit_balance(self.facility, patient.pk),
            "available": selectors.deposit_available(self.facility, patient.pk),
            "entries": DepositEntry.objects.filter(facility=self.facility, patient=patient).select_related(
                "receipt", "invoice", "created_by__staff_profile")[:200],
            "refunds": self.refund_rows().filter(patient=patient, invoice__isnull=True)[:50]}))

    @extend_schema(request=s.DepositInput, responses={200: s.ReceiptSerializer, 201: s.ReceiptSerializer})
    def post(self, request, patient_id):
        """Receive a deposit. Needs an Idempotency-Key header."""
        return self.paid(*cashdesk.receive_deposit(
            patient_id=self.patient(patient_id).pk, key=self.key(), **self.valid(s.DepositInput), **self.scope()))


class DepositRefundView(DepositAccountView):
    http_method_names = ["post", "options"]

    @extend_schema(request=s.RefundInput, responses={201: s.RefundSerializer})
    def post(self, request, patient_id):
        refund = cashdesk.request_refund(patient_id=self.patient(patient_id).pk, **self.valid(s.RefundInput), **self.scope())
        return Response(self.show(s.RefundSerializer, self.refund_rows().get(pk=refund.pk)), status=CREATED)


class DepositMoveView(CashierView):
    modules = ("billing", "deposits")
    access = {"POST": ("deposits.write",)}

    def move(self, action, pk):
        _, created = action(invoice_id=self.one(Invoice, pk).pk, key=self.key(), **self.valid(s.AmountInput), **self.scope())
        return invoice_response(self, pk, code=CREATED if created else 200)


class ApplyDepositView(DepositMoveView):
    @extend_schema(request=s.AmountInput, responses={200: s.InvoiceSerializer, 201: s.InvoiceSerializer})
    def post(self, request, pk):
        """Use the patient's deposit for this bill. Needs an Idempotency-Key header."""
        return self.move(cashdesk.apply_deposit, pk)


class KeepAsDepositView(DepositMoveView):
    @extend_schema(request=s.AmountInput, responses={200: s.InvoiceSerializer, 201: s.InvoiceSerializer})
    def post(self, request, pk):
        """Move an overpaid amount to the patient's deposit. Needs an Idempotency-Key header."""
        return self.move(cashdesk.keep_as_deposit, pk)
