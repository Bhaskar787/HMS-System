from django.urls import path

from . import cashier_views as v

urlpatterns = [
    path("patients/<uuid:patient_id>/", v.DepositAccountView.as_view(), name="deposits-account"),
    path("patients/<uuid:patient_id>/refunds/", v.DepositRefundView.as_view(), name="deposits-refund"),
    path("invoices/<uuid:pk>/apply/", v.ApplyDepositView.as_view(), name="deposits-apply"),
    path("invoices/<uuid:pk>/keep/", v.KeepAsDepositView.as_view(), name="deposits-keep"),
]
