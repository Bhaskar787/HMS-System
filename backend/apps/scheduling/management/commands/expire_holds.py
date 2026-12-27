from django.core.management.base import BaseCommand

from apps.scheduling.services import expire_holds


class Command(BaseCommand):
    help = "Expire online holds older than 10 minutes. Run every minute."

    def handle(self, *args, **options):
        self.stdout.write(self.style.SUCCESS(f"Expired {expire_holds()} holds."))