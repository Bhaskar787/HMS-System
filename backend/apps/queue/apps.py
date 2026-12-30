from django.apps import AppConfig


class QueueConfig(AppConfig):
    """Walk-in tickets and the doctor's queue (catalog module "queue")."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.queue"
    verbose_name = "Queue and walk-in tickets"