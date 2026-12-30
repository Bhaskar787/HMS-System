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
]
