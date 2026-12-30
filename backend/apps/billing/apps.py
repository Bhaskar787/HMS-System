from django.apps import AppConfig


class BillingConfig(AppConfig):
    """Catalog modules "billing" (prices, invoices, credit notes, folio), "cashier" (shifts,
    payments, refunds) and "deposits" (advance money held for a patient)."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.billing"
    verbose_name = "Billing, cashier and deposits"
