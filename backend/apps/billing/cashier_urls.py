from django.urls import path

from . import cashier_views as v

urlpatterns = [
    path("my-shift/", v.MyShiftView.as_view(), name="cashier-my-shift"),
    path("shifts/", v.ShiftListView.as_view(), name="cashier-shifts"),
    path("shifts/<uuid:pk>/", v.ShiftView.as_view(), name="cashier-shift"),
    path("shifts/<uuid:pk>/close/", v.CloseShiftView.as_view(), name="cashier-shift-close"),
    path("shifts/<uuid:pk>/accept/", v.AcceptShiftView.as_view(), name="cashier-shift-accept"),
    path("invoices/<uuid:pk>/payments/", v.PaymentView.as_view(), name="cashier-payment"),
    path("invoices/<uuid:pk>/refunds/", v.InvoiceRefundView.as_view(), name="cashier-invoice-refund"),
    path("refunds/", v.RefundListView.as_view(), name="cashier-refunds"),
    path("refunds/<uuid:pk>/pay/", v.RefundPayView.as_view(), name="cashier-refund-pay"),
    path("refunds/<uuid:pk>/withdraw/", v.RefundWithdrawView.as_view(), name="cashier-refund-withdraw"),
    path("receipts/<uuid:pk>/", v.ReceiptView.as_view(), name="cashier-receipt"),
    path("gateways/", v.GatewayListView.as_view(), name="cashier-gateways"),
]
