import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0006_securityauditevent_audit_facility_time_idx"),
        ("identity", "0014_rolepermissionchange_role_change_time_idx_and_more"),
        ("laboratory", "0012_review_guards"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="LabCriticalNotification",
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
                ("sealed_revision", models.PositiveIntegerField()),
                (
                    "assessment",
                    models.CharField(
                        choices=[
                            ("within_limits", "Within configured limits"),
                            ("critical_matched", "Critical rule matched"),
                            (
                                "assessment_unavailable",
                                "Critical assessment unavailable",
                            ),
                            ("ambiguous_rule", "Ambiguous critical rule"),
                        ],
                        max_length=24,
                    ),
                ),
                (
                    "basis",
                    models.CharField(
                        choices=[
                            ("pinned_rule", "Published pinned rule"),
                            ("missing_rule", "No applicable approved rule"),
                            (
                                "invalid_context",
                                "Unavailable observation or specimen context",
                            ),
                            ("multiple_rules", "Multiple applicable pinned rules"),
                        ],
                        max_length=16,
                    ),
                ),
                (
                    "evaluator_version",
                    models.PositiveSmallIntegerField(default=1, editable=False),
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
                    "department",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="core.department",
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
                    "observation",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="critical_assessment",
                        to="laboratory.labobservation",
                    ),
                ),
                (
                    "order",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="critical_notifications",
                        to="laboratory.laborder",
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
                    "predecessor",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="successor_assessments",
                        to="laboratory.labcriticalnotification",
                    ),
                ),
                (
                    "recipient",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="identity.practitionerprofile",
                    ),
                ),
                (
                    "result_set",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="critical_notifications",
                        to="laboratory.labresultset",
                    ),
                ),
                (
                    "rule",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="laboratory.labreferencerule",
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
                "ordering": ["-created_at", "-id"],
            },
        ),
        migrations.CreateModel(
            name="LabCriticalEvent",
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
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("communicated", "Synthetic in-app delivery recorded"),
                            ("failed", "Synthetic delivery failed"),
                            ("recipient_unresolved", "Recipient unavailable"),
                            ("acknowledged", "Recipient acknowledged"),
                            ("returned", "Revision returned"),
                            ("superseded", "Revision superseded"),
                            ("invalidated", "Pinned specimen invalidated"),
                        ],
                        max_length=24,
                    ),
                ),
                ("sequence", models.PositiveIntegerField()),
                (
                    "idempotency_key",
                    models.CharField(editable=False, max_length=128, null=True),
                ),
                (
                    "scenario",
                    models.CharField(blank=True, editable=False, max_length=12),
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
                    "recipient",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="identity.practitionerprofile",
                    ),
                ),
                (
                    "replacement",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="laboratory.labresultset",
                    ),
                ),
                (
                    "review_decision",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="laboratory.labreviewdecision",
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
                    "notification",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="events",
                        to="laboratory.labcriticalnotification",
                    ),
                ),
            ],
            options={
                "ordering": ["-sequence"],
            },
        ),
        migrations.AddIndex(
            model_name="labcriticalnotification",
            index=models.Index(
                fields=["facility", "department", "-created_at"],
                name="lab_critical_worklist",
            ),
        ),
        migrations.AddConstraint(
            model_name="labcriticalnotification",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("evaluator_version", 1), ("sealed_revision__gte", 2)
                ),
                name="lab_critical_sealed_revision",
            ),
        ),
        migrations.AddConstraint(
            model_name="labcriticalnotification",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("assessment__in", ["within_limits", "critical_matched"]),
                        ("basis", "pinned_rule"),
                        ("rule__isnull", False),
                    ),
                    models.Q(
                        ("assessment", "assessment_unavailable"),
                        ("basis__in", ["missing_rule", "invalid_context"]),
                        ("rule__isnull", True),
                    ),
                    models.Q(
                        ("assessment", "ambiguous_rule"),
                        ("basis", "multiple_rules"),
                        ("rule__isnull", True),
                    ),
                    _connector="OR",
                ),
                name="lab_critical_assessment_basis",
            ),
        ),
        migrations.AddConstraint(
            model_name="labcriticalevent",
            constraint=models.UniqueConstraint(
                fields=("notification", "sequence"), name="lab_critical_event_sequence"
            ),
        ),
        migrations.AddConstraint(
            model_name="labcriticalevent",
            constraint=models.UniqueConstraint(
                condition=models.Q(
                    (
                        "kind__in",
                        [
                            "communicated",
                            "acknowledged",
                            "returned",
                            "superseded",
                            "invalidated",
                        ],
                    )
                ),
                fields=("notification", "kind"),
                name="lab_critical_one_terminal_event",
            ),
        ),
        migrations.AddConstraint(
            model_name="labcriticalevent",
            constraint=models.UniqueConstraint(
                condition=models.Q(("idempotency_key__isnull", False)),
                fields=("actor", "idempotency_key"),
                name="lab_critical_command_key",
            ),
        ),
        migrations.AddConstraint(
            model_name="labcriticalevent",
            constraint=models.CheckConstraint(
                condition=models.Q(("sequence__gte", 1)),
                name="lab_critical_positive_sequence",
            ),
        ),
        migrations.AddConstraint(
            model_name="labcriticalevent",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("idempotency_key__isnull", False),
                        ("kind__in", ["communicated", "failed"]),
                        ("recipient__isnull", False),
                        ("replacement__isnull", True),
                        ("review_decision__isnull", True),
                        ("scenario__in", ["delivered", "failed"]),
                        ("specimen_event__isnull", True),
                    ),
                    models.Q(
                        ("idempotency_key__isnull", False),
                        ("kind", "recipient_unresolved"),
                        ("recipient__isnull", True),
                        ("replacement__isnull", True),
                        ("review_decision__isnull", True),
                        ("scenario__in", ["delivered", "failed"]),
                        ("specimen_event__isnull", True),
                    ),
                    models.Q(
                        ("idempotency_key__isnull", False),
                        ("kind", "acknowledged"),
                        ("recipient__isnull", False),
                        ("replacement__isnull", True),
                        ("review_decision__isnull", True),
                        ("scenario", ""),
                        ("specimen_event__isnull", True),
                    ),
                    models.Q(
                        ("idempotency_key__isnull", True),
                        ("recipient__isnull", True),
                        ("scenario", ""),
                        models.Q(
                            models.Q(
                                ("kind", "returned"),
                                ("replacement__isnull", True),
                                ("review_decision__isnull", False),
                                ("specimen_event__isnull", True),
                            ),
                            models.Q(
                                ("kind", "superseded"),
                                ("replacement__isnull", False),
                                ("review_decision__isnull", True),
                                ("specimen_event__isnull", True),
                            ),
                            models.Q(
                                ("kind", "invalidated"),
                                ("replacement__isnull", True),
                                ("review_decision__isnull", True),
                                ("specimen_event__isnull", False),
                            ),
                            _connector="OR",
                        ),
                    ),
                    _connector="OR",
                ),
                name="lab_critical_event_shape",
            ),
        ),
    ]
