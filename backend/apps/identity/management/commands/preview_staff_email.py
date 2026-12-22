"""Render a synthetic, credential-free staff email preview."""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.template.loader import render_to_string


class Command(BaseCommand):
    help = "Print a synthetic HTML staff invitation preview in development."
    requires_system_checks = []

    def handle(self, *args, **options):
        if settings.HMS_ENVIRONMENT != "development" or not settings.DEBUG:
            raise CommandError("Email previews are available only in development with DEBUG enabled.")
        self.stdout.write(render_to_string("identity/staff_email.html", {
            "name": "Demo Staff",
            "username": "demo.staff",
            "purpose": "invite",
            "action_url": "http://127.0.0.1:5173/login",
            "code": "12345678",
            "expires": "Example expiry",
            "support": "Contact your hospital administrator.",
        }))
