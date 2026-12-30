import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("laboratory", "0016_report_guards"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="LabReportPublication",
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
                ("sequence", models.PositiveIntegerField()),
                (
                    "action",
                    models.CharField(
                        choices=[
                            ("issue", "Synthetic issue"),
                            ("disclose", "Synthetic disclosure clearance"),
                            ("amend", "Amendment registered"),
                            ("withdraw", "Withdrawn"),
                            ("invalidate", "Specimen-related invalidation"),
                        ],
                        max_length=16,
                    ),
                ),
                (
                    "reason",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("synthetic_issue", "Synthetic issuance review"),
                            (
                                "synthetic_disclosure_review",
                                "Synthetic disclosure review",
                            ),
                            ("synthetic_correction", "Synthetic result correction"),
                            ("synthetic_safety_hold", "Synthetic safety hold"),
                            ("synthetic_identity_hold", "Synthetic identity hold"),
                        ],
                        max_length=32,
                    ),
                ),
                (
                    "idempotency_key",
                    models.CharField(editable=False, max_length=128, null=True),
                ),
                (
                    "actor",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "artifact",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="laboratory.labreportartifact",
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
                    "previous_version",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="laboratory.labreportversion",
                    ),
                ),
                (
                    "report",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="publications",
                        to="laboratory.labreport",
                    ),
                ),
                (
                    "specimen_event",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="laboratory.labspecimenevent",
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
                        related_name="publications",
                        to="laboratory.labreportversion",
                    ),
                ),
            ],
            options={
                "ordering": ["-sequence"],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("report", "sequence"), name="lab_publication_sequence"
                    ),
                    models.UniqueConstraint(
                        fields=("version", "action"), name="lab_publication_action_once"
                    ),
                    models.UniqueConstraint(
                        condition=models.Q(("idempotency_key__isnull", False)),
                        fields=("actor", "idempotency_key"),
                        name="lab_publication_command_key",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("sequence__gte", 1)),
                        name="lab_publication_positive_sequence",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            models.Q(
                                ("action", "issue"),
                                ("artifact__isnull", False),
                                ("idempotency_key__isnull", False),
                                ("reason", "synthetic_issue"),
                                ("specimen_event__isnull", True),
                            ),
                            models.Q(
                                ("action", "disclose"),
                                ("artifact__isnull", False),
                                ("idempotency_key__isnull", False),
                                ("previous_version__isnull", True),
                                ("reason", "synthetic_disclosure_review"),
                                ("specimen_event__isnull", True),
                            ),
                            models.Q(
                                ("action", "amend"),
                                ("artifact__isnull", True),
                                ("idempotency_key__isnull", False),
                                ("previous_version__isnull", False),
                                ("reason", "synthetic_correction"),
                                ("specimen_event__isnull", True),
                            ),
                            models.Q(
                                ("action", "withdraw"),
                                ("artifact__isnull", True),
                                ("idempotency_key__isnull", False),
                                ("previous_version__isnull", True),
                                (
                                    "reason__in",
                                    [
                                        "synthetic_safety_hold",
                                        "synthetic_identity_hold",
                                    ],
                                ),
                                ("specimen_event__isnull", True),
                            ),
                            models.Q(
                                ("action", "invalidate"),
                                ("artifact__isnull", True),
                                ("idempotency_key__isnull", True),
                                ("previous_version__isnull", True),
                                ("reason", ""),
                                ("specimen_event__isnull", False),
                            ),
                            _connector="OR",
                        ),
                        name="lab_publication_event_shape",
                    ),
                ],
            },
        ),
    ]
