"""HTTP for the "narcotics" module."""
from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework.decorators import api_view
from rest_framework.response import Response

from apps.core.audit import record_security_event
from apps.identity.access import department_for_request
from apps.patients.selectors import authorized_patients
from apps.stores.models import InventoryItem, StockBatch, Store
from apps.stores.selectors import stock_on_hand

from . import narcotics, selectors, serializers as shapes
from .models import ControlledDrugCount, ControlledDrugRegister
from .views import access, checked, current_facility, readable_errors


def _store_and_item(facility, data):
    return (get_object_or_404(Store, pk=data["store_id"], facility=facility),
            get_object_or_404(InventoryItem, pk=data["item_id"], facility=facility, is_narcotic=True))


@extend_schema(responses=OpenApiTypes.OBJECT)
@api_view(["GET"])
@access("read", "narcotics")
def balances(request):
    return Response(selectors.controlled_balances(current_facility(request)))


@extend_schema(parameters=[shapes.RegisterQuery], responses=OpenApiTypes.OBJECT)
@api_view(["GET"])
@access("read", "narcotics")
def register(request):
    """The register of one drug in one store, newest first, with its batches and counts."""
    facility = current_facility(request)
    store, item = _store_and_item(facility, checked(shapes.RegisterQuery, request.query_params))
    rows = list(ControlledDrugRegister.objects.filter(facility=facility, store=store, item=item).select_related(
        "batch", "patient", "created_by", "witness")[:300])
    visible = set(authorized_patients(request, facility).filter(
        pk__in=[row.patient_id for row in rows if row.patient_id]).values_list("pk", flat=True))
    record_security_event(
        request=request, actor=request.user, facility=facility, action="narcotics.register.viewed", result="success",
        resource_type="controlled_register", resource_id=item.sku, metadata={"store": store.code, "entries": len(rows)},
    )
    counts = ControlledDrugCount.objects.filter(facility=facility, store=store, item=item).select_related("created_by", "witness")[:60]
    return Response({
        "entries": [{
            "id": str(row.pk), "sequence": row.sequence, "created_at": row.created_at.isoformat(), "entry_type": row.entry_type,
            "batch_no": row.batch.batch_no, "quantity": str(row.quantity), "qty_delta": str(row.qty_delta),
            "balance_after": str(row.balance_after), "reference": row.reference, "reason": row.reason,
            "patient": None if row.patient is None else f"{row.patient.uhid} {row.patient.name}" if row.patient_id in visible else "Restricted",
            "prescriber": row.prescriber, "recorded_by": row.created_by.username if row.created_by else None,
            "witness": row.witness.username if row.witness else None,
        } for row in rows],
        "batches": [{"id": row["batch_id"], "batch_no": row["batch_no"], "qty_on_hand": row["qty_on_hand"]}
                    for row in stock_on_hand(facility, store=store, item=item, include_expired=True)],
        "counts": [selectors.count_data(row) for row in counts],
    })


@extend_schema(request=shapes.CountInput, responses={201: OpenApiTypes.OBJECT})
@api_view(["POST"])
@access("write", "narcotics")
@readable_errors
def counts(request):
    facility = current_facility(request)
    data = checked(shapes.CountInput, request.data)
    store, item = _store_and_item(facility, data)
    witness = narcotics.verify_witness(request, facility, department_for_request(request), data["witness"])
    row = narcotics.record_count(facility=facility, store=store, item_id=item.pk, counted_quantity=data["counted_quantity"],
                                 note=data["note"], actor=request.user, witness=witness, request=request)
    return Response(selectors.count_data(row), status=201)


@extend_schema(request=shapes.ControlledAdjustmentInput, responses={201: OpenApiTypes.OBJECT})
@api_view(["POST"])
@access("adjust", "narcotics")
@readable_errors
def adjustments(request):
    facility = current_facility(request)
    data = checked(shapes.ControlledAdjustmentInput, request.data)
    store, item = _store_and_item(facility, data)
    batch = get_object_or_404(StockBatch, pk=data["batch_id"], facility=facility, item=item)
    witness = narcotics.verify_witness(request, facility, department_for_request(request), data["witness"])
    entry = narcotics.adjust_controlled_stock(facility=facility, store=store, item=item, batch=batch, qty_delta=data["qty_delta"],
                                              reason=data["reason"], actor=request.user, witness=witness, request=request)
    return Response({"id": str(entry.pk), "qty_delta": str(entry.qty_delta)}, status=201)
