from django.core.management.base import BaseCommand

from apps.scheduling.services import mark_no_shows


class Command(BaseCommand):
    help = "Mark booked appointments as no-show when the patient never came. Run nightly."

    def handle(self, *args, **options):
        self.stdout.write(self.style.SUCCESS(f"Marked {mark_no_shows()} appointments as no-show."))