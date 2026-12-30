from django.urls import path

from . import views

app_name = "call_centre"
urlpatterns = [
    path("enquiries/", views.EnquiryListView.as_view(), name="enquiries"),
    path("enquiries/<uuid:enquiry_id>/", views.EnquiryView.as_view(), name="enquiry"),
    path("enquiries/<uuid:enquiry_id>/calls/", views.CallBackView.as_view(), name="call-back"),
    path("enquiries/<uuid:enquiry_id>/assign/", views.AssignView.as_view(), name="assign"),
    path("enquiries/<uuid:enquiry_id>/patient/", views.LinkView.as_view(), name="link"),
    path("enquiries/<uuid:enquiry_id>/booking/", views.BookView.as_view(), name="book"),
    path("staff/", views.StaffView.as_view(), name="staff"),
    path("patients/", views.PatientSearchView.as_view(), name="patients"),
    path("availability/", views.AvailabilityView.as_view(), name="availability"),
]
