from django.urls import path

from . import narcotics_views as views

urlpatterns = [
    path("balances/", views.balances, name="narcotics-balances"),
    path("register/", views.register, name="narcotics-register"),
    path("counts/", views.counts, name="narcotics-counts"),
    path("adjustments/", views.adjustments, name="narcotics-adjustments"),
]
