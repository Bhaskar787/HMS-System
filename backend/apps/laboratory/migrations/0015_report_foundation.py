import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0006_securityauditevent_audit_facility_time_idx"),
        ("laboratory", "0014_critical_guards"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="LabReport",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("number", models.CharField(max_length=40, unique=True)),
                ("sequence", models.PositiveBigIntegerField()),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "facility",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="core.facility",
                    ),
                ),
                (
                    "order",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="internal_report",
                        to="laboratory.laborder",
                    ),
                ),
                (
                    "updated_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="LabReportVersion",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("number", models.PositiveIntegerField()),
                ("template", models.CharField(max_length=32)),
                ("snapshot", models.JSONField()),
                ("sealed_at", models.DateTimeField(null=True)),
                ("expected_order_revision", models.PositiveIntegerField()),
                ("idempotency_key", models.CharField(editable=False, max_length=128)),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "invalidated_by",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="laboratory.labspecimenevent",
                    ),
                ),
                (
                    "report",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="versions",
                        to="laboratory.labreport",
                    ),
                ),
                (
                    "requested_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "updated_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "ordering": ["-number"],
            },
        ),
        migrations.CreateModel(
            name="LabReportResult",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("snapshot", models.JSONField()),
                (
                    "authorization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="laboratory.labreviewdecision",
                    ),
                ),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "ordered_test",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="laboratory.laborderedtest",
                    ),
                ),
                (
                    "result_set",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="report_entries",
                        to="laboratory.labresultset",
                    ),
                ),
                (
                    "updated_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "verification",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="laboratory.labreviewdecision",
                    ),
                ),
                (
                    "version",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="manifest",
                        to="laboratory.labreportversion",
                    ),
                ),
            ],
            options={
                "ordering": ["ordered_test__position", "id"],
            },
        ),
        migrations.CreateModel(
            name="LabReportArtifact",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("attempt", models.PositiveIntegerField()),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("pending", "Pending"),
                            ("ready", "Ready"),
                            ("failed", "Failed"),
                        ],
                        default="pending",
                        max_length=12,
                    ),
                ),
                ("key", models.CharField(editable=False, max_length=128)),
                ("lease_until", models.DateTimeField()),
                ("finished_at", models.DateTimeField(null=True)),
                ("content_hash", models.CharField(blank=True, max_length=64)),
                ("size", models.PositiveIntegerField(null=True)),
                ("failure_code", models.CharField(blank=True, max_length=32)),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "requested_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "updated_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "version",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="artifacts",
                        to="laboratory.labreportversion",
                    ),
                ),
            ],
            options={
                "ordering": ["-attempt"],
            },
        ),
        migrations.AddConstraint(
            model_name="labreport",
            constraint=models.UniqueConstraint(
                fields=("facility", "sequence"), name="lab_report_facility_sequence"
            ),
        ),
        migrations.AddConstraint(
            model_name="labreport",
            constraint=models.CheckConstraint(
                condition=models.Q(("sequence__gte", 1)),
                name="lab_report_positive_sequence",
            ),
        ),
        migrations.AddConstraint(
            model_name="labreportversion",
            constraint=models.UniqueConstraint(
                fields=("report", "number"), name="lab_report_version_number"
            ),
        ),
        migrations.AddConstraint(
            model_name="labreportversion",
            constraint=models.UniqueConstraint(
                fields=("requested_by", "idempotency_key"),
                name="lab_report_prepare_key",
            ),
        ),
        migrations.AddConstraint(
            model_name="labreportversion",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("expected_order_revision__gte", 1), ("number__gte", 1)
                ),
                name="lab_report_positive_version",
            ),
        ),
        migrations.AddConstraint(
            model_name="labreportresult",
            constraint=models.UniqueConstraint(
                fields=("version", "ordered_test"), name="lab_report_result_once"
            ),
        ),
        migrations.AddConstraint(
            model_name="labreportartifact",
            constraint=models.UniqueConstraint(
                fields=("version", "attempt"), name="lab_report_artifact_attempt"
            ),
        ),
        migrations.AddConstraint(
            model_name="labreportartifact",
            constraint=models.UniqueConstraint(
                fields=("requested_by", "key"), name="lab_report_generate_key"
            ),
        ),
        migrations.AddConstraint(
            model_name="labreportartifact",
            constraint=models.UniqueConstraint(
                condition=models.Q(("status__in", ["pending", "ready"])),
                fields=("version",),
                name="lab_report_one_active_artifact",
            ),
        ),
        migrations.AddConstraint(
            model_name="labreportartifact",
            constraint=models.CheckConstraint(
                condition=models.Q(("attempt__gte", 1)),
                name="lab_report_positive_attempt",
            ),
        ),
        migrations.AddConstraint(
            model_name="labreportartifact",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("content_hash", ""),
                        ("failure_code", ""),
                        ("finished_at__isnull", True),
                        ("size__isnull", True),
                        ("status", "pending"),
                    ),
                    models.Q(
                        ("content_hash__regex", "^[0-9a-f]{64}$"),
                        ("failure_code", ""),
                        ("finished_at__isnull", False),
                        ("size__gt", 0),
                        ("size__isnull", False),
                        ("status", "ready"),
                    ),
                    models.Q(
                        ("content_hash", ""),
                        (
                            "failure_code__in",
                            [
                                "render_failed",
                                "storage_failed",
                                "version_ineligible",
                                "lease_expired",
                            ],
                        ),
                        ("finished_at__isnull", False),
                        ("size__isnull", True),
                        ("status", "failed"),
                    ),
                    _connector="OR",
                ),
                name="lab_report_artifact_outcome",
            ),
        ),
    ]
