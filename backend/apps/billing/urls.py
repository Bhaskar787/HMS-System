from django.urls import path

from . import views as v

ACCOUNT, INVOICE = "accounts/<uuid:patient_id>/", "invoices/<uuid:pk>/"

urlpatterns = [
    path("setup/", v.SetupView.as_view(), name="billing-setup"),
    path("taxes/", v.TaxListView.as_view(), name="billing-taxes"),
    path("taxes/<uuid:pk>/retire/", v.TaxRetireView.as_view(), name="billing-tax-retire"),
    path("payers/", v.PayerListView.as_view(), name="billing-payers"),
    path("payers/<uuid:pk>/", v.PayerView.as_view(), name="billing-payer"),
    path("services/", v.ServiceListView.as_view(), name="billing-services"),
    path("services/<uuid:pk>/", v.ServiceView.as_view(), name="billing-service"),
    path("services/<uuid:pk>/prices/", v.PriceView.as_view(), name="billing-prices"),
    path("services/<uuid:pk>/package/", v.PackageView.as_view(), name="billing-package"),
    path("unpriced/", v.UnpricedView.as_view(), name="billing-unpriced"),
    path("accounts/", v.AccountListView.as_view(), name="billing-accounts"),
    path(ACCOUNT, v.AccountView.as_view(), name="billing-account"),
    path(ACCOUNT + "charges/", v.DeskChargeView.as_view(), name="billing-desk-charge"),
    path(ACCOUNT + "drafts/", v.DraftView.as_view(), name="billing-draft"),
    path("charges/<uuid:pk>/waive/", v.WaiveChargeView.as_view(), name="billing-waive-charge"),
    path("folios/", v.FolioListView.as_view(), name="billing-folios"),
    path("invoices/", v.InvoiceListView.as_view(), name="billing-invoices"),
    path(INVOICE, v.InvoiceView.as_view(), name="billing-invoice"),
    path(INVOICE + "discount/", v.DiscountView.as_view(), name="billing-discount"),
    path(INVOICE + "discount/decision/", v.DiscountDecisionView.as_view(), name="billing-discount-decision"),
    path(INVOICE + "finalise/", v.FinaliseView.as_view(), name="billing-finalise"),
    path(INVOICE + "credit-notes/", v.CreditNoteView.as_view(), name="billing-credit-note"),
    path(INVOICE + "credit/", v.CreditApprovalView.as_view(), name="billing-credit"),
    path("approvals/", v.ApprovalsView.as_view(), name="billing-approvals"),
    path("refunds/<uuid:pk>/decision/", v.RefundDecisionView.as_view(), name="billing-refund-decision"),
]
