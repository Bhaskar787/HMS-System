from django.urls import path

from . import views

urlpatterns = [
    path("settings/", views.SettingsView.as_view(), name="blood-bank-settings"),
    path("donors/", views.DonorListView.as_view(), name="blood-bank-donors"),
    path("donors/<uuid:donor_id>/screenings/", views.DonorScreeningView.as_view(), name="blood-bank-donor-screening"),
    path("donations/", views.DonationListView.as_view(), name="blood-bank-donations"),
    path("donations/<uuid:donation_id>/tti/", views.TtiScreeningView.as_view(), name="blood-bank-tti"),
    path("components/", views.ComponentListView.as_view(), name="blood-bank-components"),
    path("components/<uuid:component_id>/release/", views.ComponentReleaseView.as_view(), name="blood-bank-component-release"),
    path("components/<uuid:component_id>/discard/", views.ComponentDiscardView.as_view(), name="blood-bank-component-discard"),
    path("expiry-alerts/", views.ExpiryAlertsView.as_view(), name="blood-bank-expiry-alerts"),
    path("requests/", views.BloodRequestListView.as_view(), name="blood-bank-requests"),
    path("requests/<uuid:request_id>/cancel/", views.BloodRequestCancelView.as_view(), name="blood-bank-request-cancel"),
    path("requests/<uuid:request_id>/crossmatch/", views.CrossMatchCreateView.as_view(), name="blood-bank-crossmatch"),
    path("crossmatches/<uuid:crossmatch_id>/release/", views.CrossMatchReleaseView.as_view(), name="blood-bank-crossmatch-release"),
    path("requests/<uuid:request_id>/issue/", views.IssueUnitView.as_view(), name="blood-bank-issue"),
    path("issues/<uuid:issue_id>/transfusion/start/", views.StartTransfusionView.as_view(), name="blood-bank-transfusion-start"),
    path("transfusions/<uuid:transfusion_id>/complete/", views.CompleteTransfusionView.as_view(), name="blood-bank-transfusion-complete"),
    path("transfusions/<uuid:transfusion_id>/reactions/", views.ReactionCreateView.as_view(), name="blood-bank-reaction"),
]
