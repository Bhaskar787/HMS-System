import datetime as dt

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.scheduling.services import generate_slots


class Command(BaseCommand):
    help = "Create slots from doctor schedules for the next N days. Run nightly."

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=30, help="How many days ahead.")

    def handle(self, *args, **options):
        today = timezone.localdate()
        created = generate_slots(today, today + dt.timedelta(days=options["days"]))
        self.stdout.write(self.style.SUCCESS(f"Created {created} new slots."))