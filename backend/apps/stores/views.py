from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.identity.access import facility_for_request
from apps.identity.permissions import require_module, require_permission

from .models import (
    GoodsReceiptNote,
    InventoryItem,
    PurchaseOrder,
    StockBatch,
    StockBatchCorrection,
    Store,
    StoreIndent,
    Vendor,
)
from .selectors import near_expiry_batches, reorder_alerts, stock_on_hand, trace_batch_recall
from .services import (
    adjust_stock,
    approve_purchase_order,
    create_indent,
    create_purchase_order,
    decide_batch_correction,
    issue_indent,
    receive_grn,
    request_batch_correction,
)

STORES_READ = [require_module("stores"), require_permission("stores.read")]
STORES_WRITE = [require_module("stores"), require_permission("stores.write")]
STORES_APPROVE = [require_module("stores"), require_permission("stores.approve")]


def _facility(request):
    facility = facility_for_request(request)
    if facility is None:
        raise PermissionDenied("Select a facility you are authorized to access.")
    return facility


def _message(exc) -> str:
    if isinstance(exc, DjangoValidationError):
        return " ".join(exc.messages)
    if isinstance(exc, InventoryItem.DoesNotExist):
        return "Choose an active item of this facility."
    if isinstance(exc, PurchaseOrder.DoesNotExist):
        return "Purchase order not found."
    return "Some details are missing or not valid. Check the form and try again."


def _enforce_method_access(request):
    perms = STORES_READ if request.method == "GET" else STORES_WRITE
    for perm in perms:
        if not perm().has_permission(request, None):
            raise PermissionDenied("Insufficient stores permission.")
    return _facility(request)


class StoreSerializer(serializers.ModelSerializer):
    class Meta:
        model = Store
        fields = ("id", "code", "name", "kind", "is_active")


class VendorSerializer(serializers.ModelSerializer):
    class Meta:
        model = Vendor
        fields = ("id", "code", "name", "tax_number", "contact_phone", "contact_email", "is_active")


class InventoryItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = InventoryItem
        fields = (
            "id",
            "sku",
            "name",
            "generic_name",
            "category",
            "purchase_unit",
            "issue_unit",
            "conversion_factor",
            "min_level",
            "max_level",
            "reorder_level",
            "abc_class",
            "ved_class",
            "is_narcotic",
            "is_high_alert",
            "is_lasa",
            "is_active",
        )


@api_view(["GET", "POST"])
def store_locations(request):
    facility = _enforce_method_access(request)
    if request.method == "GET":
        return Response(StoreSerializer(Store.objects.filter(facility=facility), many=True).data)
    ser = StoreSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    try:
        row = Store.objects.create(tenant=facility.tenant, facility=facility, **ser.validated_data)
    except IntegrityError:
        return Response({"detail": "That code is already used at this facility."}, status=status.HTTP_400_BAD_REQUEST)
    return Response(StoreSerializer(row).data, status=status.HTTP_201_CREATED)


@api_view(["GET", "POST"])
def store_vendors(request):
    facility = _enforce_method_access(request)
    if request.method == "GET":
        return Response(VendorSerializer(Vendor.objects.filter(facility=facility), many=True).data)
    ser = VendorSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    try:
        row = Vendor.objects.create(tenant=facility.tenant, facility=facility, **ser.validated_data)
    except IntegrityError:
        return Response({"detail": "That code is already used at this facility."}, status=status.HTTP_400_BAD_REQUEST)
    return Response(VendorSerializer(row).data, status=status.HTTP_201_CREATED)


@api_view(["GET", "POST"])
def store_items(request):
    facility = _enforce_method_access(request)
    if request.method == "GET":
        return Response(InventoryItemSerializer(InventoryItem.objects.filter(facility=facility), many=True).data)
    ser = InventoryItemSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    try:
        row = InventoryItem.objects.create(tenant=facility.tenant, facility=facility, **ser.validated_data)
    except IntegrityError:
        return Response({"detail": "That code is already used at this facility."}, status=status.HTTP_400_BAD_REQUEST)
    return Response(InventoryItemSerializer(row).data, status=status.HTTP_201_CREATED)


@api_view(["GET"])
@permission_classes(STORES_READ)
def stock_summary(request):
    facility = _facility(request)
    store_id = request.GET.get("store_id")
    store = get_object_or_404(Store, pk=store_id, facility=facility) if store_id else None
    include_expired = request.GET.get("include_expired") == "true"
    balances = stock_on_hand(facility, store=store, include_expired=include_expired)
    days = int(request.GET.get("near_expiry_days") or 90)
    return Response({
        "balances": balances,
        "reorder_alerts": reorder_alerts(facility),
        "near_expiry": near_expiry_batches(facility, days=days),
    })


@api_view(["GET"])
@permission_classes(STORES_READ)
def ledger_entries(request):
    facility = _facility(request)
    batch_no = (request.GET.get("batch_no") or "").strip()
    if batch_no:
        return Response(trace_batch_recall(facility, batch_no))
    from .models import StockLedger
    rows = StockLedger.objects.filter(facility=facility).select_related("store", "item", "batch", "created_by")[:200]
    return Response([
        {
            "id": str(r.id),
            "store_code": r.store.code,
            "sku": r.item.sku,
            "item_name": r.item.name,
            "batch_no": r.batch.batch_no,
            "movement_type": r.movement_type,
            "qty_delta": str(r.qty_delta),
            "unit_cost": str(r.unit_cost),
            "reference_type": r.reference_type,
            "reference_id": r.reference_id,
            "reason": r.reason,
            "actor": r.created_by.username if r.created_by_id else None,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ])


def _serialize_po(po: PurchaseOrder) -> dict:
    return {
        "id": str(po.id),
        "po_number": po.po_number,
        "store_id": str(po.store_id),
        "store_code": po.store.code,
        "vendor_id": str(po.vendor_id),
        "vendor_name": po.vendor.name,
        "status": po.status,
        "total_amount": str(po.total_amount),
        "notes": po.notes,
        "created_at": po.created_at.isoformat(),
        "approved_at": po.approved_at.isoformat() if po.approved_at else None,
        "lines": [
            {
                "id": str(l.id),
                "item_id": str(l.item_id),
                "sku": l.item.sku,
                "item_name": l.item.name,
                "qty_ordered": str(l.qty_ordered),
                "qty_received": str(l.qty_received),
                "unit_cost": str(l.unit_cost),
            }
            for l in po.lines.select_related("item").all()
        ],
    }


@api_view(["GET", "POST"])
def purchase_orders(request):
    facility = _enforce_method_access(request)
    if request.method == "GET":
        rows = PurchaseOrder.objects.filter(facility=facility).select_related("store", "vendor")[:100]
        return Response([_serialize_po(po) for po in rows])
    store = get_object_or_404(Store, pk=request.data.get("store_id"), facility=facility)
    vendor = get_object_or_404(Vendor, pk=request.data.get("vendor_id"), facility=facility)
    try:
        po = create_purchase_order(
            facility=facility,
            store=store,
            vendor=vendor,
            lines=request.data.get("lines") or [],
            actor=request.user,
            notes=request.data.get("notes") or "",
        )
    except (DjangoValidationError, InventoryItem.DoesNotExist, KeyError, TypeError, ValueError) as exc:
        return Response({"detail": _message(exc)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(_serialize_po(po), status=status.HTTP_201_CREATED)


@api_view(["POST"])
@permission_classes(STORES_APPROVE)
def purchase_order_approve(request, po_id):
    facility = _facility(request)
    try:
        po = approve_purchase_order(facility=facility, po_id=po_id, actor=request.user, request=request)
    except PurchaseOrder.DoesNotExist:
        return Response({"detail": "Purchase order not found."}, status=status.HTTP_404_NOT_FOUND)
    except DjangoValidationError as exc:
        return Response({"detail": _message(exc)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(_serialize_po(po))


@api_view(["GET", "POST"])
def grns(request):
    facility = _enforce_method_access(request)
    if request.method == "GET":
        rows = GoodsReceiptNote.objects.filter(facility=facility).select_related("store", "vendor")[:100]
        return Response([
            {
                "id": str(g.id),
                "grn_number": g.grn_number,
                "store_code": g.store.code,
                "vendor_name": g.vendor.name,
                "invoice_no": g.invoice_no,
                "qc_passed": g.qc_passed,
                "received_at": g.received_at.isoformat(),
            }
            for g in rows
        ])
    store = get_object_or_404(Store, pk=request.data.get("store_id"), facility=facility)
    vendor = get_object_or_404(Vendor, pk=request.data.get("vendor_id"), facility=facility)
    try:
        grn = receive_grn(
            facility=facility,
            store=store,
            vendor=vendor,
            lines=request.data.get("lines") or [],
            actor=request.user,
            purchase_order_id=request.data.get("purchase_order_id") or None,
            invoice_no=request.data.get("invoice_no") or "",
            qc_passed=serializers.BooleanField().run_validation(request.data.get("qc_passed", True)),
            request=request,
        )
    except (DjangoValidationError, PurchaseOrder.DoesNotExist, InventoryItem.DoesNotExist, KeyError, TypeError, ValueError) as exc:
        return Response({"detail": _message(exc)}, status=status.HTTP_400_BAD_REQUEST)
    return Response({"id": str(grn.id), "grn_number": grn.grn_number}, status=status.HTTP_201_CREATED)


def _serialize_indent(indent: StoreIndent) -> dict:
    return {
        "id": str(indent.id),
        "indent_number": indent.indent_number,
        "from_store_id": str(indent.from_store_id),
        "from_store_code": indent.from_store.code,
        "to_store_id": str(indent.to_store_id),
        "to_store_code": indent.to_store.code,
        "status": indent.status,
        "created_at": indent.created_at.isoformat(),
        "issued_at": indent.issued_at.isoformat() if indent.issued_at else None,
        "lines": [
            {
                "id": str(l.id),
                "item_id": str(l.item_id),
                "sku": l.item.sku,
                "item_name": l.item.name,
                "qty_requested": str(l.qty_requested),
                "qty_issued": str(l.qty_issued),
            }
            for l in indent.lines.select_related("item").all()
        ],
    }


@api_view(["GET", "POST"])
def indents(request):
    facility = _enforce_method_access(request)
    if request.method == "GET":
        rows = StoreIndent.objects.filter(facility=facility).select_related("from_store", "to_store")[:100]
        return Response([_serialize_indent(row) for row in rows])
    from_store = get_object_or_404(Store, pk=request.data.get("from_store_id"), facility=facility)
    to_store = get_object_or_404(Store, pk=request.data.get("to_store_id"), facility=facility)
    try:
        row = create_indent(
            facility=facility,
            from_store=from_store,
            to_store=to_store,
            lines=request.data.get("lines") or [],
        )
    except (DjangoValidationError, InventoryItem.DoesNotExist, KeyError, TypeError, ValueError) as exc:
        return Response({"detail": _message(exc)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(_serialize_indent(row), status=status.HTTP_201_CREATED)


@api_view(["POST"])
@permission_classes(STORES_APPROVE)
def indent_issue(request, indent_id):
    facility = _facility(request)
    try:
        row = issue_indent(facility=facility, indent_id=indent_id, actor=request.user, request=request)
    except StoreIndent.DoesNotExist:
        return Response({"detail": "Store indent not found."}, status=status.HTTP_404_NOT_FOUND)
    except DjangoValidationError as exc:
        return Response({"detail": _message(exc)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(_serialize_indent(row))


@api_view(["POST"])
@permission_classes(STORES_APPROVE)
def stock_adjustment(request):
    facility = _facility(request)
    store = get_object_or_404(Store, pk=request.data.get("store_id"), facility=facility)
    item = get_object_or_404(InventoryItem, pk=request.data.get("item_id"), facility=facility)
    batch = get_object_or_404(StockBatch, pk=request.data.get("batch_id"), facility=facility, item=item)
    try:
        from decimal import Decimal
        qty_delta = Decimal(str(request.data.get("qty_delta", "0")))
        entry = adjust_stock(
            facility=facility,
            store=store,
            item=item,
            batch=batch,
            qty_delta=qty_delta,
            reason=request.data.get("reason") or "",
            actor=request.user,
            request=request,
        )
    except (DjangoValidationError, ValueError, ArithmeticError) as exc:
        return Response({"detail": _message(exc)}, status=status.HTTP_400_BAD_REQUEST)
    return Response({"id": str(entry.id), "qty_delta": str(entry.qty_delta)}, status=status.HTTP_201_CREATED)


class StockBatchItemSerializer(serializers.ModelSerializer):
    item_id = serializers.UUIDField(read_only=True)
    sku = serializers.CharField(source="item.sku", read_only=True)
    item_name = serializers.CharField(source="item.name", read_only=True)
    vendor_name = serializers.CharField(source="vendor.name", read_only=True, default=None)

    class Meta:
        model = StockBatch
        fields = ("id", "item_id", "sku", "item_name", "vendor_name", "batch_no", "expiry_date", "unit_cost", "mrp")


class StockBatchCorrectionRequestSerializer(serializers.Serializer):
    batch_id = serializers.UUIDField()
    expiry_date = serializers.DateField(required=False, allow_null=True)
    unit_cost = serializers.DecimalField(max_digits=14, decimal_places=2, required=False, allow_null=True)
    mrp = serializers.DecimalField(max_digits=14, decimal_places=2, required=False, allow_null=True)
    reason = serializers.CharField(max_length=250)


class StockBatchCorrectionDecisionSerializer(serializers.Serializer):
    approve = serializers.BooleanField()
    decision_note = serializers.CharField(max_length=250, required=False, allow_blank=True, default="")


class StockBatchCorrectionSerializer(serializers.ModelSerializer):
    batch_no = serializers.CharField(source="batch.batch_no", read_only=True)
    sku = serializers.CharField(source="batch.item.sku", read_only=True)
    item_name = serializers.CharField(source="batch.item.name", read_only=True)
    requested_by = serializers.CharField(source="created_by.username", read_only=True, default=None)
    decided_by_username = serializers.CharField(source="decided_by.username", read_only=True, default=None)

    class Meta:
        model = StockBatchCorrection
        fields = (
            "id", "batch_id", "batch_no", "sku", "item_name", "status",
            "old_expiry_date", "old_unit_cost", "old_mrp",
            "new_expiry_date", "new_unit_cost", "new_mrp",
            "reason", "requested_by", "created_at",
            "decided_by_username", "decided_at", "decision_note",
        )


class StoreBatchListView(APIView):
    permission_classes = STORES_READ

    @extend_schema(responses=StockBatchItemSerializer(many=True))
    def get(self, request):
        facility = _facility(request)
        rows = StockBatch.objects.filter(facility=facility).select_related("item", "vendor")[:200]
        return Response(StockBatchItemSerializer(rows, many=True).data)


class StockBatchCorrectionView(APIView):
    def get_permissions(self):
        return [p() for p in (STORES_READ if self.request.method == "GET" else STORES_WRITE)]

    @extend_schema(responses=StockBatchCorrectionSerializer(many=True))
    def get(self, request):
        facility = _facility(request)
        rows = StockBatchCorrection.objects.filter(facility=facility).select_related(
            "batch__item", "created_by", "decided_by"
        )[:100]
        return Response(StockBatchCorrectionSerializer(rows, many=True).data)

    @extend_schema(request=StockBatchCorrectionRequestSerializer, responses=StockBatchCorrectionSerializer)
    def post(self, request):
        facility = _facility(request)
        form = StockBatchCorrectionRequestSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        kwargs = {"facility": facility, "batch_id": data["batch_id"], "reason": data["reason"], "actor": request.user, "request": request}
        if "expiry_date" in data:
            kwargs["expiry_date"] = data["expiry_date"]
        if data.get("unit_cost") is not None:
            kwargs["unit_cost"] = data["unit_cost"]
        if data.get("mrp") is not None:
            kwargs["mrp"] = data["mrp"]
        try:
            row = request_batch_correction(**kwargs)
        except StockBatch.DoesNotExist:
            return Response({"detail": "Batch not found."}, status=status.HTTP_404_NOT_FOUND)
        except DjangoValidationError as exc:
            return Response({"detail": _message(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(StockBatchCorrectionSerializer(row).data, status=status.HTTP_201_CREATED)


class StockBatchCorrectionDecideView(APIView):
    permission_classes = STORES_APPROVE

    @extend_schema(request=StockBatchCorrectionDecisionSerializer, responses=StockBatchCorrectionSerializer)
    def post(self, request, correction_id):
        facility = _facility(request)
        form = StockBatchCorrectionDecisionSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        try:
            row = decide_batch_correction(
                facility=facility,
                correction_id=correction_id,
                approve=data["approve"],
                decision_note=data.get("decision_note", ""),
                actor=request.user,
                request=request,
            )
        except StockBatchCorrection.DoesNotExist:
            return Response({"detail": "Batch correction request not found."}, status=status.HTTP_404_NOT_FOUND)
        except DjangoValidationError as exc:
            return Response({"detail": _message(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(StockBatchCorrectionSerializer(row).data)
