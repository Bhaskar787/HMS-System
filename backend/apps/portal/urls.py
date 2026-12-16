from django.urls import path

from . import views

urlpatterns = [
    path("register/", views.register, name="portal-register"),
    path("link/", views.link, name="portal-link"),
    path("login/", views.login, name="portal-login"),
    path("me/", views.me, name="portal-me"),
]