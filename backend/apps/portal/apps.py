from django.apps import AppConfig


class PortalConfig(AppConfig):
    """Patient portal: what patients do themselves online (register, log in, book, pay)."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.portal"
    verbose_name = "Patient portal"

    def ready(self):
        from . import checks  # noqa: F401
