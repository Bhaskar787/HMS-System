from django.core.management.base import BaseCommand

from apps.queue.services import mark_walk_in_no_shows


class Command(BaseCommand):
    help = "Mark walk-in tickets from earlier days that were never seen as no-show. Run nightly."

    def handle(self, *args, **options):
        self.stdout.write(self.style.SUCCESS(f"Marked {mark_walk_in_no_shows()} walk-in tickets as no-show."))