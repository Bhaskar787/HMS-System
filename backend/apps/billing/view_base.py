"""What every billing endpoint shares: module, permission, facility, patient visibility, errors."""
import re

from django.core.exceptions import ObjectDoesNotExist
from django.db import IntegrityError
from django.db.models import Q
from rest_framework import status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response

from apps.identity.access import department_for_request, user_has_permission
from apps.ipd.views import FacilityView
from apps.patients.models import Patient
from apps.patients.selectors import authorized_patients

from . import invoices, selectors, serializers as s
from .base import BillingConflict
from .models import Invoice, Refund

CREATED = status.HTTP_201_CREATED
KEY = re.compile(r"[A-Za-z0-9._~-]{8,80}")


def invoice_response(view, invoice_id, *, code=200):
    return Response(view.show(s.InvoiceSerializer, view.invoice_detail(invoice_id)), status=code)


class BillingView(FacilityView):
    modules = ("billing",)
    default_access = ("billing.read",)

    def handle_exception(self, exc):
        if isinstance(exc, BillingConflict):
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        if isinstance(exc, IntegrityError):
            return Response({"detail": "Someone else changed this at the same moment. Reload and try again."}, status=status.HTTP_409_CONFLICT)
        if isinstance(exc, ObjectDoesNotExist):
            exc = NotFound("Not found.")
        return super().handle_exception(exc)

    def show(self, serializer, data, **kwargs):
        return serializer(data, context={"user_id": self.request.user.pk}, **kwargs).data

    def may(self, code) -> bool:
        return user_has_permission(
            self.request.user, code, facility=self.facility, department=department_for_request(self.request))

    def key(self) -> str:
        """The caller's promise that a repeat of this request is the same request."""
        key = self.request.headers.get("Idempotency-Key", "")
        if not KEY.fullmatch(key):
            raise ValidationError({"detail": "An Idempotency-Key header of 8 to 80 characters is required."})
        return key

    def patients(self):
        """Visible under any permission this endpoint accepts. Merged records are left out."""
        seen = Q(pk__in=[])
        for code in self.codes():
            seen |= Q(pk__in=authorized_patients(self.request, self.facility, (code,)).values("pk"))
        return Patient.objects.filter(seen)

    def patient(self, patient_id):
        patient = self.patients().filter(pk=patient_id).first()
        if patient is None:
            raise NotFound("Patient not found.")
        return patient

    def seen(self, rows):
        """Only rows about patients the caller may see."""
        return rows.filter(selectors.visible_patients(self.request, self.facility, self.codes()), facility=self.facility)

    def one(self, model, pk):
        row = self.seen(model.objects.all()).filter(pk=pk).first()
        if row is None:
            raise NotFound("Not found.")
        return row

    def invoice_rows(self, invoices_):
        return selectors.with_balances(self.seen(invoices_)).select_related("patient", "payer", "admission__encounter")

    def refund_rows(self):
        return self.seen(Refund.objects.select_related("patient", "invoice", "created_by__staff_profile", "decided_by__staff_profile"))

    def invoice_detail(self, invoice_id) -> Invoice:
        row = self.invoice_rows(Invoice.objects.filter(pk=invoice_id)).select_related(
            "settings", "patient", "payer", "admission__encounter", "finalised_by__staff_profile", "discount_by__staff_profile",
            "discount_approved_by__staff_profile").prefetch_related(
            "lines__credits", "credit_notes__lines__invoice_line", "credit_notes__created_by__staff_profile", "receipts__tenders",
            "receipts__created_by__staff_profile", "receipts__payer", "deposit_entries__created_by__staff_profile",
            "credit_approvals__created_by__staff_profile", "credit_approvals__payer", "refunds__created_by__staff_profile",
            "refunds__decided_by__staff_profile").first()
        if row is None:
            raise NotFound("Invoice not found.")
        draft = row.status == Invoice.Status.DRAFT
        row.discount_needs_approval = draft and row.discount_approved_by_id is None and invoices.discount_needs_approval(
            row, invoices.current_settings(self.facility))
        row.refundable = selectors.money.ZERO if draft else selectors.refundable(row)
        row.deposit_available = selectors.deposit_available(self.facility, row.patient_id)
        return row
