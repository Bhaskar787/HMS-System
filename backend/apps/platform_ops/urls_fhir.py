from django.urls import re_path

from . import views_fhir

urlpatterns = [
    re_path(r"^metadata/?$", views_fhir.fhir_metadata, name="fhir-metadata"),
    re_path(r"^(?P<resource_type>[A-Za-z]+)/?$", views_fhir.fhir_search, name="fhir-search"),
    re_path(
        r"^(?P<resource_type>[A-Za-z]+)/(?P<resource_id>[A-Za-z0-9._-]+)/?$",
        views_fhir.fhir_read,
        name="fhir-read",
    ),
]
