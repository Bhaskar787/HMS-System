from django.core.management.base import BaseCommand

from apps.core.models import Facility
from apps.platform_ops.outbox import relay_outbox_events


class Command(BaseCommand):
    help = "Relay pending or due-retry outbox events for enabled facilities."

    def add_arguments(self, parser):
        parser.add_argument("--facility", type=str, default="", help="Optional facility code filter.")
        parser.add_argument("--limit", type=int, default=50, help="Maximum events to claim per run.")

    def handle(self, *args, **options):
        facility = None
        if options["facility"]:
            facility = Facility.objects.get(code=options["facility"])
        summary = relay_outbox_events(facility=facility, limit=options["limit"])
        self.stdout.write(
            self.style.SUCCESS(
                f"Processed={summary['processed']} delivered={summary['delivered']} "
                f"failed={summary['failed']} dead_letter={summary['dead_letter']} skipped={summary['skipped']}"
            )
        )
