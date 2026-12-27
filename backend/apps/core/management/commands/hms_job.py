"""Run one repeat-safe job under a PostgreSQL session advisory lock."""
import time
from datetime import timedelta

from django.conf import settings
from django.core.management import BaseCommand, CommandError, call_command
from django.db import connection
from django.utils import timezone

LOCKS = {"generate_slots": 713001, "expire_holds": 713002, "mark_no_shows": 713003, "cleanup": 713004,
         "mark_walk_in_no_shows": 713005}   # walk-in tickets (apps.queue), nightly


class Command(BaseCommand):
    def add_arguments(self, parser):
        parser.add_argument("job", choices=LOCKS)

    def handle(self, *args, **options):
        job = options["job"]
        start = time.monotonic()
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_try_advisory_lock(%s)", [LOCKS[job]])
            locked = cursor.fetchone()[0]
        if not locked:
            self.stdout.write(f"{job} skipped: already running")
            return
        self.stdout.write(f"{job} started")
        try:
            if job == "cleanup":
                from apps.portal.models import OTPChallenge
                from apps.scheduling.models import BookingRequest
                cutoff = timezone.now() - timedelta(days=max(1, settings.OTP_CHALLENGE_RETENTION_DAYS))
                # Only expired challenges. Keep abuse buckets and assisted verification evidence.
                n, _ = OTPChallenge.objects.filter(expires_at__lt=cutoff).delete()
                k, _ = BookingRequest.objects.filter(expires_at__lt=timezone.now()).delete()
                result = f"challenges={n} booking_keys={k}"
            else:
                call_command(job, stdout=self.stdout)
                result = "completed"
            self.stdout.write(f"{job} success {result} duration={time.monotonic()-start:.3f}s")
        except Exception:
            raise CommandError(f"{job} failed duration={time.monotonic()-start:.3f}s") from None
        finally:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_unlock(%s)", [LOCKS[job]])
