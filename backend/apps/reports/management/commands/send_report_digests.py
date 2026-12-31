from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.reports import builder
from apps.reports.models import ReportDigestSchedule


class Command(BaseCommand):
    help = "Send scheduled email report digests due for the current Nepal hour (or --all)."

    def add_arguments(self, parser):
        parser.add_argument("--all", action="store_true", help="Send all active schedules regardless of hour.")

    def handle(self, *args, **options):
        hour_nepal = timezone.now().astimezone(builder.NEPAL_TZ).hour
        qs = ReportDigestSchedule.unscoped.filter(is_active=True).select_related("facility")
        if not options["all"]:
            qs = qs.filter(send_hour_nepal=hour_nepal)
        sent = 0
        for sched in qs:
            run = builder.send_digest(facility=sched.facility, schedule_id=sched.pk)
            if run.status == "sent":
                sent += 1
        self.stdout.write(f"Processed {qs.count()} digest schedules, sent={sent}.")
