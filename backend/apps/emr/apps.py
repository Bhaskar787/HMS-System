from django.apps import AppConfig


class EmrConfig(AppConfig):
    """OPD and EMR (catalog module "emr"): encounters and, in later steps, vitals,
    notes, diagnoses, prescriptions and orders."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.emr"
    verbose_name = "OPD and EMR"