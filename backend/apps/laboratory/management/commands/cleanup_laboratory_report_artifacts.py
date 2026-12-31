"""Reclaim failed synthetic files and expired generation reservations."""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from apps.core.audit import record_security_event

from ... import report_storage
from ...models import LabOrder, LabReportArtifact
from ...order_access import require_synthetic_database

Status = LabReportArtifact.Status


@transaction.atomic
def _close_if_expired(artifact_id, order_id):
    LabOrder.objects.select_for_update().get(pk=order_id)
    artifact = LabReportArtifact.objects.select_for_update().select_related("version__report").get(pk=artifact_id)
    if artifact.status == Status.PENDING and artifact.lease_until <= timezone.now():
        artifact.finished_at = timezone.now()
        artifact.status = Status.FAILED
        artifact.failure_code = "lease_expired"
        artifact.save(update_fields=["finished_at", "status", "failure_code", "updated_at"])
        report = artifact.version.report
        record_security_event(request=None, actor=artifact.requested_by, facility=report.facility,
                              action="laboratory.report.generation_failed", result="success",
                              resource_type="laboratory.labreport", resource_id=report.pk,
                              metadata={"attempt": artifact.attempt, "reason_code": "lease_expired"})
    return artifact.status == Status.FAILED


class Command(BaseCommand):
    help = "Expire abandoned synthetic generation attempts and remove their unready private files."

    def handle(self, *args, **options):
        try:
            require_synthetic_database(isolated_only=True)
        except PermissionDenied:
            raise CommandError("An isolated synthetic laboratory database is required.") from None
        rows = LabReportArtifact.objects.filter(Q(status=Status.FAILED) | Q(
            status=Status.PENDING, lease_until__lte=timezone.now(),
        )).values_list("pk", "version__report__order_id")
        count = 0
        for artifact_id, order_id in rows.iterator():
            if _close_if_expired(artifact_id, order_id):
                try:
                    report_storage.discard(artifact_id)
                except report_storage.ArtifactStorageError:
                    raise CommandError("Private artifact cleanup failed.") from None
                count += 1
        self.stdout.write(f"Checked {count} failed generation attempts.")
