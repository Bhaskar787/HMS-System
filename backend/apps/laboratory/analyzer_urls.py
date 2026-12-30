from django.urls import path

from . import analyzer_review_views as review
from . import analyzer_views as views

urlpatterns = [
    path("analyzers/inbox/", review.InboxView.as_view(), name="analyzer-review-inbox"),
    path("analyzers/inbox/<uuid:message_id>/", review.ReviewMessageView.as_view(), name="analyzer-review-detail"),
    path("analyzers/inbox/<uuid:message_id>/reviews/", review.ReviewHistoryView.as_view(), name="analyzer-review-history"),
    path("analyzers/inbox/<uuid:message_id>/import/", review.ImportView.as_view(), name="analyzer-review-import"),
    path("instruments/", views.InstrumentsView.as_view(), name="analyzer-instruments"),
    path("instruments/<uuid:instrument_id>/", views.InstrumentView.as_view(), name="analyzer-instrument"),
    path("instruments/<uuid:instrument_id>/profiles/", views.ProfilesView.as_view(), name="analyzer-profiles"),
    path("instruments/<uuid:instrument_id>/profiles/<uuid:profile_id>/activate/", views.ActivateView.as_view(),
         name="analyzer-profile-activate"),
    path("instruments/<uuid:instrument_id>/suspend/", views.SuspendView.as_view(), name="analyzer-suspend"),
    path("instruments/<uuid:instrument_id>/credentials/rotate/", views.RotateView.as_view(), name="analyzer-rotate"),
    path("instruments/<uuid:instrument_id>/credentials/<uuid:credential_id>/revoke/", views.RevokeView.as_view(),
         name="analyzer-revoke"),
    path("device/inbox/", views.IntakeView.as_view(), name="analyzer-intake"),
]
