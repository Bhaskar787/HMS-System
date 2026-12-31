from django.urls import path

from . import views

urlpatterns = [
    path("modalities/", views.ModalityListView.as_view(), name="radiology-modalities"),
    path("procedures/", views.ProcedureListView.as_view(), name="radiology-procedures"),
    path("templates/", views.TemplateListView.as_view(), name="radiology-templates"),
    path("orders/", views.OrderListView.as_view(), name="radiology-orders"),
    path("orders/<uuid:order_id>/", views.OrderDetailView.as_view(), name="radiology-order-detail"),
    path("orders/<uuid:order_id>/schedule/", views.OrderScheduleView.as_view(), name="radiology-order-schedule"),
    path("orders/<uuid:order_id>/cancel/", views.OrderCancelView.as_view(), name="radiology-order-cancel"),
    path("orders/<uuid:order_id>/mpps/", views.MppsUpdateView.as_view(), name="radiology-order-mpps"),
    path("orders/<uuid:order_id>/dose/", views.DoseLogCreateView.as_view(), name="radiology-order-dose"),
    path("orders/<uuid:order_id>/report/", views.ReportDraftView.as_view(), name="radiology-order-report"),
    path("orders/<uuid:order_id>/report/authorise/", views.ReportAuthoriseView.as_view(), name="radiology-order-report-authorise"),
    path("orders/<uuid:order_id>/report/addenda/", views.ReportAddendumView.as_view(), name="radiology-order-report-addenda"),
    path("mwl/", views.ModalityWorklistView.as_view(), name="radiology-mwl"),
]
