"""Read one encrypted synthetic staff email on an interactive local terminal."""
import json
import os
import stat
import sys
import uuid

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.core import crypto
from apps.identity.staff_email import local_mail_directory
from apps.identity.models import StaffEmailDelivery
from django.utils import timezone


class Command(BaseCommand):
    help = "Consume a synthetic staff email from the private development outbox."
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument("--delivery", required=True, type=uuid.UUID)

    def handle(self, *args, **options):
        if not sys.stdout.isatty() or settings.STAFF_EMAIL_MODE != "local":
            raise CommandError("An interactive local email terminal is required.")
        try:
            delivery = StaffEmailDelivery.objects.select_related("user").get(pk=options["delivery"], status="sent")
            if (not delivery.user.credential_expires_at or delivery.user.credential_expires_at <= timezone.now()
                    or delivery.user.credential_purpose != delivery.purpose
                    or delivery.user.staff_email_deliveries.first().pk != delivery.pk):
                raise ValueError()
            with local_mail_directory() as fd:
                name = str(options["delivery"]) + ".mail"
                handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=fd)
                with os.fdopen(handle) as stream:
                    info = os.fstat(stream.fileno())
                    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                            or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1 or info.st_size > 65536):
                        raise ValueError()
                    message = json.loads(crypto.decrypt(stream.read()))
                if not message["recipient"].lower().endswith("@example.test"):
                    raise ValueError()
                os.unlink(name, dir_fd=fd)
        except Exception:
            raise CommandError("No available synthetic email for this delivery.") from None
        self.stdout.write(message["subject"] + "\n" + message["body"])
