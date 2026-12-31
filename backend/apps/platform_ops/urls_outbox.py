from django.urls import path

from . import views_outbox

urlpatterns = [
    path("events/", views_outbox.outbox_events, name="outbox-events"),
    path("events/<uuid:event_id>/replay/", views_outbox.outbox_event_replay, name="outbox-event-replay"),
    path("relay/", views_outbox.outbox_relay, name="outbox-relay"),
    path("subscriptions/", views_outbox.outbox_subscriptions, name="outbox-subscriptions"),
]
