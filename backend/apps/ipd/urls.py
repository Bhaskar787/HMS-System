from django.urls import path

from . import views as v

ONE = "admissions/<uuid:admission_id>/"

urlpatterns = [
    path("setup/", v.SetupView.as_view(), name="ipd-setup"),
    path("wards/", v.WardListView.as_view(), name="ipd-wards"),
    path("wards/<uuid:pk>/", v.WardView.as_view(), name="ipd-ward"),
    path("rooms/", v.RoomListView.as_view(), name="ipd-rooms"),
    path("rooms/<uuid:pk>/", v.RoomView.as_view(), name="ipd-room"),
    path("bed-classes/", v.BedClassListView.as_view(), name="ipd-bed-classes"),
    path("bed-classes/<uuid:pk>/", v.BedClassView.as_view(), name="ipd-bed-class"),
    path("checklist-items/", v.ChecklistItemListView.as_view(), name="ipd-checklist-items"),
    path("checklist-items/<uuid:pk>/", v.ChecklistItemView.as_view(), name="ipd-checklist-item"),
    path("beds/", v.BedListView.as_view(), name="ipd-beds"),
    path("beds/<uuid:pk>/", v.BedView.as_view(), name="ipd-bed"),
    path("beds/<uuid:bed_id>/state/", v.BedStateView.as_view(), name="ipd-bed-state"),
    path("beds/<uuid:bed_id>/reservation/", v.BedReservationView.as_view(), name="ipd-bed-reservation"),
    path("beds/<uuid:bed_id>/history/", v.BedHistoryView.as_view(), name="ipd-bed-history"),
    path("board/", v.BoardView.as_view(), name="ipd-board"),
    path("admission-requests/", v.WaitingRequestsView.as_view(), name="ipd-admission-requests"),
    path("patients/<uuid:patient_id>/admit-options/", v.AdmitOptionsView.as_view(), name="ipd-admit-options"),
    path("leaving/", v.LeavingView.as_view(), name="ipd-leaving"),
    path("admissions/", v.AdmissionListView.as_view(), name="ipd-admissions"),
    path(ONE, v.AdmissionView.as_view(), name="ipd-admission"),
    path(ONE + "particulars/", v.ParticularsView.as_view(), name="ipd-particulars"),
    path(ONE + "cancel/", v.CancelAdmissionView.as_view(), name="ipd-admission-cancel"),
    path(ONE + "transfer/", v.TransferView.as_view(), name="ipd-transfer"),
    path(ONE + "doctor/", v.TakeOverView.as_view(), name="ipd-doctor"),
    path(ONE + "rounds/", v.RoundsView.as_view(), name="ipd-rounds"),
    path(ONE + "checklist/", v.ChecklistView.as_view(), name="ipd-checklist"),
    path(ONE + "summary/", v.SummaryView.as_view(), name="ipd-summary"),
    path(ONE + "summary/sign/", v.SummarySignView.as_view(), name="ipd-summary-sign"),
    path(ONE + "summary/addenda/", v.SummaryAddendumView.as_view(), name="ipd-summary-addenda"),
    path(ONE + "discharge/", v.DischargeView.as_view(), name="ipd-discharge"),
    path(ONE + "clearance/", v.ClearanceView.as_view(), name="ipd-clearance"),
    path(ONE + "gate-pass/", v.GatePassView.as_view(), name="ipd-gate-pass"),
]
