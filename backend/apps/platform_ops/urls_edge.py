from django.urls import path

from . import views_edge

urlpatterns = [
    path("nodes/", views_edge.edge_nodes, name="edge-nodes"),
    path("heartbeat/", views_edge.edge_heartbeat, name="edge-heartbeat"),
    path("zpl-templates/", views_edge.zpl_templates, name="edge-zpl-templates"),
    path("zpl-templates/<uuid:template_id>/render/", views_edge.zpl_template_render, name="edge-zpl-render"),
    path("queue/", views_edge.edge_queue, name="edge-queue"),
    path("queue/ingest/", views_edge.edge_queue_ingest, name="edge-queue-ingest"),
    path("downtime/snapshots/", views_edge.downtime_snapshots, name="edge-downtime-snapshots"),
    path("downtime/back-entries/", views_edge.downtime_back_entries, name="edge-downtime-back-entries"),
    path(
        "downtime/back-entries/<uuid:entry_id>/review/",
        views_edge.downtime_back_entry_review,
        name="edge-downtime-back-entry-review",
    ),
]
