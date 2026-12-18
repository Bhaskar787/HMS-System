from django.urls import path

from . import views

urlpatterns = [
    path("register/", views.register, name="portal-register"),
    path("link/", views.link, name="portal-link"),
    path("login/", views.login, name="portal-login"),
    path("me/", views.me, name="portal-me"),
    path("doctors/", views.doctors, name="portal-doctors"),
    path("slots/free/", views.free_slots, name="portal-free-slots"),
    path("appointments/", views.my_appointments, name="portal-appointments"),
    path("appointments/<int:appointment_id>/", views.my_appointment, name="portal-appointment"),
    path("appointments/<int:appointment_id>/cancel/", views.cancel_my_appointment, name="portal-appointment-cancel"),
    path("appointments/<int:appointment_id>/pay/", views.pay_my_appointment, name="portal-appointment-pay"),
]