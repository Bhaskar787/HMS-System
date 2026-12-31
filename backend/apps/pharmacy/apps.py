from django.apps import AppConfig


class PharmacyConfig(AppConfig):
    """Catalog modules "pharmacy" (dispensing, returns, safety rules) and "narcotics"
    (controlled drug register, counts and corrections)."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.pharmacy"
    verbose_name = "Pharmacy & Narcotics"

    def ready(self):
        from . import signals  # noqa: F401
