from django.urls import path

from . import views

urlpatterns = [
    path("config/", views.PacsConfigView.as_view(), name="pacs-config"),
    path("studies/", views.PacsStudyLinkListView.as_view(), name="pacs-studies"),
]
