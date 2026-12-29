import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0006_securityauditevent_audit_facility_time_idx"),
        ("identity", "0014_rolepermissionchange_role_change_time_idx_and_more"),
        ("laboratory", "0010_result_guards"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="LabReviewDecision",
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
                ("result_number", models.PositiveIntegerField()),
                ("sealed_revision", models.PositiveIntegerField()),
                ("sequence", models.PositiveSmallIntegerField()),
                (
                    "action",
                    models.CharField(
                        choices=[
                            ("verify", "Independently verified"),
                            ("authorize", "Clinically authorized"),
                            ("return", "Returned for correction"),
                        ],
                        max_length=12,
                    ),
                ),
                (
                    "professional_role",
                    models.CharField(
                        choices=[
                            ("Lab technologist", "Lab technologist"),
                            ("Pathologist", "Pathologist"),
                        ],
                        max_length=20,
                    ),
                ),
                (
                    "reason",
                    models.CharField(
                        blank=True,
                        choices=[
                            (
                                "synthetic_value_check",
                                "Synthetic value requires correction",
                            ),
                            (
                                "synthetic_context_check",
                                "Synthetic specimen or reference context requires correction",
                            ),
                        ],
                        max_length=32,
                    ),
                ),
                ("idempotency_key", models.CharField(editable=False, max_length=128)),
            ],
            options={
                "ordering": ["-sequence", "id"],
            },
        ),
        migrations.RemoveConstraint(
            model_name="labresultset",
            name="lab_result_one_current",
        ),
        migrations.RemoveConstraint(
            model_name="labresultset",
            name="lab_result_submission",
        ),
        migrations.AddField(
            model_name="labresultset",
            name="review_version",
            field=models.PositiveSmallIntegerField(default=0),
        ),
        migrations.AddField(
            model_name="labresultset",
            name="supersedes",
            field=models.OneToOneField(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="successor",
                to="laboratory.labresultset",
            ),
        ),
        migrations.AlterField(
            model_name="labresultset",
            name="state",
            field=models.CharField(
                choices=[
                    ("working", "Working"),
                    ("submitted", "Submitted for verification"),
                    ("verified", "Independently verified"),
                    ("authorized", "Clinically authorized"),
                    ("returned", "Returned for correction"),
                ],
                default="working",
                max_length=12,
            ),
        ),
        migrations.AddConstraint(
            model_name="labresultset",
            constraint=models.UniqueConstraint(
                condition=models.Q(
                    ("invalidated_by__isnull", True),
                    models.Q(("state", "returned"), _negated=True),
                ),
                fields=("ordered_test",),
                name="lab_result_one_current",
            ),
        ),
        migrations.AddConstraint(
            model_name="labresultset",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("review_version", 0),
                        ("state", "working"),
                        ("submitted_at__isnull", True),
                        ("submitted_by__isnull", True),
                    ),
                    models.Q(
                        ("submitted_at__isnull", False),
                        ("submitted_by__isnull", False),
                        models.Q(
                            models.Q(("review_version", 0), ("state", "submitted")),
                            models.Q(("review_version", 1), ("state", "verified")),
                            models.Q(("review_version", 2), ("state", "authorized")),
                            models.Q(
                                ("review_version__in", [1, 2]), ("state", "returned")
                            ),
                            _connector="OR",
                        ),
                    ),
                    _connector="OR",
                ),
                name="lab_result_submission",
            ),
        ),
        migrations.AddField(
            model_name="labreviewdecision",
            name="created_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="labreviewdecision",
            name="department",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="core.department",
            ),
        ),
        migrations.AddField(
            model_name="labreviewdecision",
            name="facility",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="core.facility",
            ),
        ),
        migrations.AddField(
            model_name="labreviewdecision",
            name="practitioner",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="identity.practitionerprofile",
            ),
        ),
        migrations.AddField(
            model_name="labreviewdecision",
            name="result_set",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="review_decisions",
                to="laboratory.labresultset",
            ),
        ),
        migrations.AddField(
            model_name="labreviewdecision",
            name="reviewer",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="labreviewdecision",
            name="updated_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddConstraint(
            model_name="labreviewdecision",
            constraint=models.UniqueConstraint(
                fields=("result_set", "sequence"), name="lab_review_sequence"
            ),
        ),
        migrations.AddConstraint(
            model_name="labreviewdecision",
            constraint=models.UniqueConstraint(
                fields=("result_set", "action"), name="lab_review_action"
            ),
        ),
        migrations.AddConstraint(
            model_name="labreviewdecision",
            constraint=models.UniqueConstraint(
                fields=("facility", "reviewer", "idempotency_key"),
                name="lab_review_idempotency",
            ),
        ),
        migrations.AddConstraint(
            model_name="labreviewdecision",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("result_number__gte", 1), ("sealed_revision__gte", 2)
                ),
                name="lab_review_sealed_version",
            ),
        ),
        migrations.AddConstraint(
            model_name="labreviewdecision",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("action", "verify"),
                        ("professional_role", "Lab technologist"),
                        ("reason", ""),
                        ("sequence", 1),
                    ),
                    models.Q(
                        ("action", "authorize"),
                        ("professional_role", "Pathologist"),
                        ("reason", ""),
                        ("sequence", 2),
                    ),
                    models.Q(
                        ("action", "return"),
                        (
                            "reason__in",
                            ["synthetic_value_check", "synthetic_context_check"],
                        ),
                        models.Q(
                            models.Q(
                                ("professional_role", "Lab technologist"),
                                ("sequence", 1),
                            ),
                            models.Q(
                                ("professional_role", "Pathologist"), ("sequence", 2)
                            ),
                            _connector="OR",
                        ),
                    ),
                    _connector="OR",
                ),
                name="lab_review_decision_shape",
            ),
        ),
    ]
