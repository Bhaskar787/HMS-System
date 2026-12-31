from django.urls import path

from . import views as v

urlpatterns = [
    path("payers/", v.PayerOptionsView.as_view(), name="claims-payers"),
    path("schemes/", v.SchemeListView.as_view(), name="claims-schemes"),
    path("schemes/<uuid:pk>/", v.SchemeDetailView.as_view(), name="claims-scheme-detail"),
    path("policies/", v.PolicyListView.as_view(), name="claims-policies"),
    path("policies/<uuid:pk>/", v.PolicyDetailView.as_view(), name="claims-policy-detail"),
    path("policies/<uuid:pk>/eligibility/", v.PolicyEligibilityView.as_view(), name="claims-policy-eligibility"),
    path("preauths/", v.PreAuthorisationListView.as_view(), name="claims-preauths"),
    path("preauths/<uuid:pk>/decision/", v.PreAuthorisationDecisionView.as_view(), name="claims-preauth-decision"),
    path("eligible-invoices/", v.EligibleInvoicesView.as_view(), name="claims-eligible-invoices"),
    path("claims/", v.ClaimListView.as_view(), name="claims-list"),
    path("claims/<uuid:pk>/", v.ClaimDetailView.as_view(), name="claims-detail"),
    path("claims/<uuid:pk>/documents/", v.ClaimDocumentAddView.as_view(), name="claims-add-document"),
    path("claims/<uuid:pk>/submit/", v.ClaimSubmitView.as_view(), name="claims-submit"),
    path("claims/<uuid:pk>/adjudicate/", v.ClaimAdjudicateView.as_view(), name="claims-adjudicate"),
    path("claims/<uuid:pk>/appeal/", v.ClaimAppealView.as_view(), name="claims-appeal"),
    path("remittances/", v.RemittanceListView.as_view(), name="claims-remittances"),
    path("ageing/", v.PayerAgeingView.as_view(), name="claims-ageing"),
]
