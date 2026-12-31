from django.urls import path

from . import views

urlpatterns = [
    # CSSD
    path("cssd/machines/", views.SteriliserMachineListView.as_view(), name="cssd-machines"),
    path("cssd/trays/", views.InstrumentTrayListView.as_view(), name="cssd-trays"),
    path("cssd/cycles/", views.SterilisationCycleListView.as_view(), name="cssd-cycles"),
    path("cssd/cycles/<uuid:cycle_id>/complete/", views.CompleteSterilisationCycleView.as_view(), name="cssd-cycle-complete"),
    path("cssd/issues/", views.TrayIssueListView.as_view(), name="cssd-issues"),
    path("cssd/issues/<uuid:issue_id>/return/", views.ReturnTrayIssueView.as_view(), name="cssd-issue-return"),
    # Dietary
    path("dietary/types/", views.DietTypeListView.as_view(), name="dietary-types"),
    path("dietary/orders/", views.DietOrderListView.as_view(), name="dietary-orders"),
    path("dietary/orders/<uuid:order_id>/stop/", views.StopDietOrderView.as_view(), name="dietary-order-stop"),
    path("dietary/kitchen-meals/", views.KitchenMealListView.as_view(), name="dietary-kitchen-meals"),
    # Housekeeping & Laundry
    path("housekeeping/tasks/", views.CleaningTaskListView.as_view(), name="housekeeping-tasks"),
    path("housekeeping/tasks/<uuid:task_id>/transition/", views.CleaningTaskTransitionView.as_view(), name="housekeeping-task-transition"),
    path("housekeeping/laundry/", views.LaundryBatchListView.as_view(), name="housekeeping-laundry"),
    path("housekeeping/laundry/<uuid:batch_id>/transition/", views.LaundryBatchTransitionView.as_view(), name="housekeeping-laundry-transition"),
    # Ambulance
    path("ambulance/vehicles/", views.AmbulanceVehicleListView.as_view(), name="ambulance-vehicles"),
    path("ambulance/trips/", views.AmbulanceTripListView.as_view(), name="ambulance-trips"),
    path("ambulance/trips/<uuid:trip_id>/action/", views.AmbulanceTripActionView.as_view(), name="ambulance-trip-action"),
    # Biomedical
    path("biomedical/assets/", views.EquipmentAssetListView.as_view(), name="biomedical-assets"),
    path("biomedical/maintenance/", views.MaintenanceScheduleListView.as_view(), name="biomedical-maintenance"),
    path("biomedical/maintenance/<uuid:schedule_id>/complete/", views.CompleteMaintenanceView.as_view(), name="biomedical-maintenance-complete"),
    path("biomedical/tickets/", views.BreakdownTicketListView.as_view(), name="biomedical-tickets"),
    path("biomedical/tickets/<uuid:ticket_id>/action/", views.BreakdownTicketActionView.as_view(), name="biomedical-ticket-action"),
    # MRD
    path("mrd/folders/", views.RecordFolderListView.as_view(), name="mrd-folders"),
    path("mrd/folders/<uuid:folder_id>/borrow/", views.BorrowRecordFolderView.as_view(), name="mrd-folder-borrow"),
    path("mrd/folders/<uuid:folder_id>/return/", views.ReturnRecordFolderView.as_view(), name="mrd-folder-return"),
    path("mrd/coding-reviews/", views.CodingReviewListView.as_view(), name="mrd-coding-reviews"),
    path("mrd/birth-register/", views.BirthRegisterListView.as_view(), name="mrd-birth-register"),
    path("mrd/death-register/", views.DeathRegisterListView.as_view(), name="mrd-death-register"),
    # Feedback
    path("feedback/config/", views.FeedbackConfigView.as_view(), name="feedback-config"),
    path("feedback/entries/", views.FeedbackEntryListView.as_view(), name="feedback-entries"),
    path("feedback/entries/<uuid:entry_id>/update/", views.FeedbackEntryUpdateView.as_view(), name="feedback-entry-update"),
]
