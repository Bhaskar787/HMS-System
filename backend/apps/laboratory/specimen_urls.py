from django.urls import path

from . import specimen_views
from .models import LabCommandReceipt

Command = LabCommandReceipt.Command

urlpatterns = [
    path("receiving/", specimen_views.ReceivingWorklistView.as_view(), name="lab-receiving"),
    path("specimens/<uuid:specimen_id>/history/", specimen_views.SpecimenHistoryView.as_view(), name="lab-specimen-history"),
    path("specimens/<uuid:specimen_id>/receive/", specimen_views.DispositionCommandView.as_view(command=Command.RECEIVE),
         name="lab-specimen-receive"),
    path("specimens/<uuid:specimen_id>/accept/", specimen_views.DispositionCommandView.as_view(command=Command.ACCEPT),
         name="lab-specimen-accept"),
    path("specimens/<uuid:specimen_id>/reject/", specimen_views.RejectSpecimenView.as_view(), name="lab-specimen-reject"),
    path("specimens/<uuid:specimen_id>/invalidate/", specimen_views.InvalidateSpecimenView.as_view(), name="lab-specimen-invalidate"),
    path("specimens/<uuid:specimen_id>/recollect/", specimen_views.DispositionCommandView.as_view(command=Command.RECOLLECT),
         name="lab-specimen-recollect"),
    path("collection/", specimen_views.CollectionTasksView.as_view(), name="lab-collection-tasks"),
    path("orders/<uuid:order_id>/collect/", specimen_views.CollectSpecimenView.as_view(), name="lab-order-collect"),
    path("specimens/lookup/", specimen_views.BarcodeLookupView.as_view(), name="lab-specimen-lookup"),
    path("specimens/<uuid:specimen_id>/label/", specimen_views.LabelIssueView.as_view(), name="lab-specimen-label"),
    path("specimens/<uuid:specimen_id>/label/reprint/", specimen_views.LabelReprintView.as_view(),
         name="lab-specimen-label-reprint"),
]
