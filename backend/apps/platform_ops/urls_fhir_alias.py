from django.urls import re_path

from . import views_fhir

urlpatterns = [
    re_path(r"^metadata/?$", views_fhir.fhir_metadata_alias, name="fhir-metadata-alias"),
    re_path(r"^(?P<resource_type>[A-Za-z]+)/?$", views_fhir.fhir_search_alias, name="fhir-search-alias"),
    re_path(
        r"^(?P<resource_type>[A-Za-z]+)/(?P<resource_id>[A-Za-z0-9._-]+)/?$",
        views_fhir.fhir_read_alias,
        name="fhir-read-alias",
    ),
]
