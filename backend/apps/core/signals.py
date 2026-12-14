from django.db.models.signals import post_save
from django.dispatch import receiver

from .models import Facility


@receiver(post_save, sender=Facility)
def attach_module_flags(sender, instance, created, **kwargs):
    if not created:
        return
    from .modules import ensure_facility_modules

    ensure_facility_modules(instance)
