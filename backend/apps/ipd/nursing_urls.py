from django.urls import path

from . import nursing_views as v

ONE = "admissions/<uuid:admission_id>/"

urlpatterns = [
    path("worklist/", v.WorklistView.as_view(), name="nursing-worklist"),
    path("drug-items/", v.DrugItemsView.as_view(), name="nursing-drug-items"),
    path("handovers/", v.HandoverListView.as_view(), name="nursing-handovers"),
    path("handovers/<uuid:handover_id>/acknowledge/", v.AcknowledgeView.as_view(), name="nursing-handover-acknowledge"),
    path(ONE + "notes/", v.NursingNotesView.as_view(), name="nursing-notes"),
    path(ONE + "vitals/", v.VitalsView.as_view(), name="nursing-vitals"),
    path(ONE + "fluids/", v.FluidsView.as_view(), name="nursing-fluids"),
    path(ONE + "mar/", v.ChartView.as_view(), name="nursing-mar"),
    path(ONE + "orders/", v.OrderListView.as_view(), name="nursing-orders"),
    path("orders/<uuid:order_id>/stop/", v.StopOrderView.as_view(), name="nursing-order-stop"),
    path("orders/<uuid:order_id>/doses/", v.DosesView.as_view(), name="nursing-doses"),
]
