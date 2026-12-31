from django.urls import path

from . import views

urlpatterns = [
    path("locations/", views.store_locations, name="stores-locations"),
    path("vendors/", views.store_vendors, name="stores-vendors"),
    path("items/", views.store_items, name="stores-items"),
    path("stock/", views.stock_summary, name="stores-stock"),
    path("ledger/", views.ledger_entries, name="stores-ledger"),
    path("purchase-orders/", views.purchase_orders, name="stores-purchase-orders"),
    path("purchase-orders/<uuid:po_id>/approve/", views.purchase_order_approve, name="stores-po-approve"),
    path("grns/", views.grns, name="stores-grns"),
    path("indents/", views.indents, name="stores-indents"),
    path("indents/<uuid:indent_id>/issue/", views.indent_issue, name="stores-indent-issue"),
    path("adjustments/", views.stock_adjustment, name="stores-adjustment"),
    path("batches/", views.StoreBatchListView.as_view(), name="stores-batches"),
    path("batch-corrections/", views.StockBatchCorrectionView.as_view(), name="stores-batch-corrections"),
    path("batch-corrections/<uuid:correction_id>/decide/", views.StockBatchCorrectionDecideView.as_view(), name="stores-batch-correction-decide"),
]
