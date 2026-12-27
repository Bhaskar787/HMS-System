"""Consume a development OTP from a private outbox on a local terminal."""
import sys

from django.core.management.base import BaseCommand, CommandError

from apps.portal.local_sms import (
    LOCAL_PROVIDER, allowed_phone, local_otp_configuration_valid, private_outbox,
    purge_expired, retrieve_local_code,
)
from apps.portal.sms import DeliveryUnavailable
from django.conf import settings


class Command(BaseCommand):
    help = "Retrieve one synthetic development OTP from the private local outbox."
    requires_system_checks = []
    requires_migrations_checks = False

    def add_arguments(self, parser):
        group = parser.add_mutually_exclusive_group(required=True)
        group.add_argument("--phone")
        group.add_argument("--purge", action="store_true", help="Remove expired outbox entries.")

    def handle(self, *args, **options):
        if (not sys.stdout.isatty() or settings.PORTAL_OTP_PROVIDER != LOCAL_PROVIDER
                or not local_otp_configuration_valid()):
            raise CommandError("Local OTP retrieval requires an enabled isolated development terminal.")
        try:
            if options["purge"]:
                with private_outbox() as fd:
                    count = purge_expired(fd)
                self.stdout.write(f"Removed {count} expired entries.")
                return
            if not allowed_phone(options["phone"]):
                raise DeliveryUnavailable()
            code = retrieve_local_code(options["phone"])
        except (DeliveryUnavailable, OSError):
            raise CommandError("No available local OTP for this synthetic number.") from None
        self.stdout.write(code)
