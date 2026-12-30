from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver

from apps.emr.models import Prescription
from apps.emr.services import EncounterError
from apps.stores.models import StockLedger


@receiver(post_save, sender=StockLedger, dispatch_uid="narcotics_register")
def write_controlled_register(sender, instance, created, raw=False, **kwargs):
    if created and not raw and instance.item.is_narcotic:
        from .narcotics import register_movement
        register_movement(instance)


@receiver(pre_save, sender=Prescription, dispatch_uid="pharmacy_block_cancel")
def refuse_cancel_after_dispensing(sender, instance, raw=False, **kwargs):
    """EMR's own rule (see emr.services.cancel_prescription): once the patient holds medicines
    from it, a prescription is not cancellable. EMR holds the row lock that dispensing waits for."""
    if raw or instance._state.adding or instance.status != Prescription.Status.CANCELLED:
        return
    from .selectors import patient_holds_medicines
    if patient_holds_medicines(instance):
        raise EncounterError(
            "Medicines from this prescription were already dispensed. Ask the pharmacy to close the rest of it."
        )
