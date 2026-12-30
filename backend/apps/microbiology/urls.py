from django.urls import path

from . import views

app_name = "microbiology"
urlpatterns = [
    path("setup/", views.SetupView.as_view(), name="setup"),
    path("organisms/", views.OrganismListView.as_view(), name="organisms"),
    path("organisms/<uuid:entry_id>/", views.OrganismView.as_view(), name="organism"),
    path("antibiotics/", views.AntibioticListView.as_view(), name="antibiotics"),
    path("antibiotics/<uuid:entry_id>/", views.AntibioticView.as_view(), name="antibiotic"),
    path("people/", views.PeopleView.as_view(), name="people"),
    path("worklist/", views.WorklistView.as_view(), name="worklist"),
    path("items/<uuid:item_id>/", views.ItemView.as_view(), name="item"),
    path("items/<uuid:item_id>/results/", views.StartResultView.as_view(), name="start-result"),
    path("results/<uuid:result_id>/culture/", views.CultureView.as_view(), name="culture"),
    path("results/<uuid:result_id>/histopathology/", views.HistologyView.as_view(), name="histopathology"),
    path("antibiogram/", views.AntibiogramView.as_view(), name="antibiogram"),
]
