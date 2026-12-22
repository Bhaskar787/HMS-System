from django.urls import path

from . import otp_views, views

urlpatterns = [
    path("capabilities/", views.capabilities, name="portal-capabilities"),
    path("register/", otp_views.register, name="portal-register"),
    path("link/", otp_views.link, name="portal-link"),
    path("login/", otp_views.login, name="portal-login"),
    path("otp/verify/", otp_views.verify, name="portal-otp-verify"),
    path("recovery/<uuid:patient_id>/", otp_views.recovery, name="portal-recovery"),
    path("me/", views.me, name="portal-me"),
    path("doctors/", views.doctors, name="portal-doctors"),
    path("slots/free/", views.free_slots, name="portal-free-slots"),
    path("appointments/", views.my_appointments, name="portal-appointments"),
    path("appointments/<int:appointment_id>/", views.my_appointment, name="portal-appointment"),
    path("appointments/<int:appointment_id>/cancel/", views.cancel_my_appointment, name="portal-appointment-cancel"),
    path("appointments/<int:appointment_id>/pay/", views.pay_my_appointment, name="portal-appointment-pay"),
]