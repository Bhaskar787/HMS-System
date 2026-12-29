from django.urls import path

from . import order_views

urlpatterns = [
    path("", order_views.OrderCollectionView.as_view(), name="lab-orders"),
    path("<uuid:order_id>/", order_views.OrderDetailView.as_view(), name="lab-order-detail"),
    path("<uuid:order_id>/request-cancellation/", order_views.CancellationRequestView.as_view(),
         name="lab-order-request-cancellation"),
    path("<uuid:order_id>/cancel/", order_views.EarlyCancellationView.as_view(), name="lab-order-cancel"),
]
