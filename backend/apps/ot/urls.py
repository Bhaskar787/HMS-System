from django.urls import path

from . import views as v

ONE = "operations/<uuid:operation_id>/"

urlpatterns = [
    path("setup/", v.SetupView.as_view(), name="ot-setup"),
    path("theatres/", v.TheatreListView.as_view(), name="ot-theatres"),
    path("theatres/<uuid:pk>/", v.TheatreRowView.as_view(), name="ot-theatre"),
    path("procedures/", v.ProcedureListView.as_view(), name="ot-procedures"),
    path("procedures/<uuid:pk>/", v.ProcedureRowView.as_view(), name="ot-procedure"),
    path("checklist-lines/", v.ChecklistLineListView.as_view(), name="ot-checklist-lines"),
    path("checklist-lines/<uuid:pk>/", v.ChecklistLineRowView.as_view(), name="ot-checklist-line"),
    path("operations/", v.OperationListView.as_view(), name="ot-operations"),
    path(ONE, v.OperationView.as_view(), name="ot-operation"),
    path(ONE + "booking/", v.BookingView.as_view(), name="ot-booking"),
    path(ONE + "cancel/", v.CancelView.as_view(), name="ot-cancel"),
    path(ONE + "team/", v.TeamView.as_view(), name="ot-team"),
    path(ONE + "consents/", v.ConsentView.as_view(), name="ot-consents"),
    path(ONE + "checklists/", v.ChecklistView.as_view(), name="ot-checklists"),
    path(ONE + "leave-theatre/", v.LeaveTheatreView.as_view(), name="ot-leave-theatre"),
    path(ONE + "anaesthesia/", v.AnaesthesiaView.as_view(), name="ot-anaesthesia"),
    path(ONE + "recovery/", v.RecoveryView.as_view(), name="ot-recovery"),
    path(ONE + "implants/", v.ImplantView.as_view(), name="ot-implants"),
    path(ONE + "return/", v.ReturnView.as_view(), name="ot-return"),
    path(ONE + "note/", v.NoteView.as_view(), name="ot-note"),
    path(ONE + "note/sign/", v.NoteSignView.as_view(), name="ot-note-sign"),
    path(ONE + "note/addenda/", v.NoteAddendumView.as_view(), name="ot-note-addenda"),
    path("implant-batches/", v.ImplantBatchesView.as_view(), name="ot-implant-batches"),
    path("recall/", v.RecallView.as_view(), name="ot-recall"),
]
