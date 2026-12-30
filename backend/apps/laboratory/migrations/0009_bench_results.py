import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("identity", "0014_rolepermissionchange_role_change_time_idx_and_more"),
        ("laboratory", "0008_disposition_guards"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="laborderedtest",
            name="assigned_to",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="laboratory_work",
                to="identity.practitionerprofile",
            ),
        ),
        migrations.AddField(
            model_name="laborderedtest",
            name="work_revision",
            field=models.PositiveIntegerField(default=1),
        ),
        migrations.CreateModel(
            name="LabObservation",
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
                ("generation", models.PositiveIntegerField()),
                (
                    "availability",
                    models.CharField(
                        choices=[
                            ("observed", "Observed"),
                            ("unavailable", "Unavailable"),
                        ],
                        default="observed",
                        max_length=12,
                    ),
                ),
                (
                    "unavailable_reason",
                    models.CharField(
                        blank=True,
                        choices=[
                            (
                                "synthetic_unavailable",
                                "Synthetic observation unavailable",
                            )
                        ],
                        max_length=24,
                    ),
                ),
                ("value_type", models.CharField(max_length=7)),
                (
                    "numeric_value",
                    models.DecimalField(decimal_places=8, max_digits=20, null=True),
                ),
                ("numeric_literal", models.CharField(blank=True, max_length=24)),
                ("coded_value", models.CharField(blank=True, max_length=32)),
                ("text_value", models.CharField(blank=True, max_length=1000)),
                (
                    "reference_status",
                    models.CharField(
                        choices=[
                            ("matched", "One approved reference rule"),
                            ("missing", "No complete reference context"),
                            ("ambiguous", "Multiple applicable reference rules"),
                            ("not_applicable", "Not applicable"),
                        ],
                        max_length=16,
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
                    "parameter",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="laboratory.labparameter",
                    ),
                ),
                (
                    "reference_rule",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="result_observations",
                        to="laboratory.labreferencerule",
                    ),
                ),
                (
                    "unit",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="laboratory.labunit",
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
                "ordering": ["parameter__position", "id"],
            },
        ),
        migrations.CreateModel(
            name="LabResultSet",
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
                ("revision", models.PositiveIntegerField(default=1)),
                (
                    "state",
                    models.CharField(
                        choices=[
                            ("working", "Working"),
                            ("submitted", "Submitted for verification"),
                        ],
                        default="working",
                        max_length=12,
                    ),
                ),
                (
                    "source",
                    models.CharField(default="manual", editable=False, max_length=12),
                ),
                ("submitted_at", models.DateTimeField(null=True)),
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
                    "entered_by",
                    models.ForeignKey(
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
                        related_name="invalidated_results",
                        to="laboratory.labspecimenevent",
                    ),
                ),
                (
                    "ordered_test",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="result_sets",
                        to="laboratory.laborderedtest",
                    ),
                ),
                (
                    "submitted_by",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "test_version",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="laboratory.labtestversion",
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
            name="LabObservationSample",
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
                    "assignment",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="result_sample_links",
                        to="laboratory.labspecimenassignment",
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
                    "observation",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="sample_links",
                        to="laboratory.labobservation",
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
                    "result_set",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="sample_links",
                        to="laboratory.labresultset",
                    ),
                ),
            ],
        ),
        migrations.AddField(
            model_name="labobservation",
            name="result_set",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="observations",
                to="laboratory.labresultset",
            ),
        ),
        migrations.AddConstraint(
            model_name="labresultset",
            constraint=models.UniqueConstraint(
                fields=("ordered_test", "number"), name="lab_result_number"
            ),
        ),
        migrations.AddConstraint(
            model_name="labresultset",
            constraint=models.UniqueConstraint(
                condition=models.Q(("invalidated_by__isnull", True)),
                fields=("ordered_test",),
                name="lab_result_one_current",
            ),
        ),
        migrations.AddConstraint(
            model_name="labresultset",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("number__gte", 1), ("revision__gte", 1), ("source", "manual")
                ),
                name="lab_result_revision_source",
            ),
        ),
        migrations.AddConstraint(
            model_name="labresultset",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("state", "working"),
                        ("submitted_at__isnull", True),
                        ("submitted_by__isnull", True),
                    ),
                    models.Q(
                        ("state", "submitted"),
                        ("submitted_at__isnull", False),
                        ("submitted_by__isnull", False),
                    ),
                    _connector="OR",
                ),
                name="lab_result_submission",
            ),
        ),
        migrations.AddConstraint(
            model_name="labobservationsample",
            constraint=models.UniqueConstraint(
                condition=models.Q(("observation__isnull", True)),
                fields=("result_set", "assignment"),
                name="lab_result_baseline_sample",
            ),
        ),
        migrations.AddConstraint(
            model_name="labobservationsample",
            constraint=models.UniqueConstraint(
                fields=("observation", "assignment"),
                name="lab_observation_sample_unique",
            ),
        ),
        migrations.AddConstraint(
            model_name="labobservation",
            constraint=models.UniqueConstraint(
                fields=("result_set", "generation", "parameter"),
                name="lab_observation_slot",
            ),
        ),
        migrations.AddConstraint(
            model_name="labobservation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("generation__gte", 2),
                    ("value_type__in", ["decimal", "coded", "text"]),
                ),
                name="lab_observation_generation",
            ),
        ),
        migrations.AddConstraint(
            model_name="labobservation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("availability", "unavailable"),
                        ("coded_value", ""),
                        ("numeric_literal", ""),
                        ("numeric_value__isnull", True),
                        ("reference_status", "not_applicable"),
                        ("text_value", ""),
                        ("unavailable_reason", "synthetic_unavailable"),
                        ("unit__isnull", True),
                    ),
                    models.Q(
                        ("availability", "observed"),
                        ("unavailable_reason", ""),
                        models.Q(
                            models.Q(
                                ("coded_value", ""),
                                ("numeric_value__isnull", False),
                                ("text_value", ""),
                                ("value_type", "decimal"),
                                models.Q(("numeric_literal", ""), _negated=True),
                            ),
                            models.Q(
                                ("numeric_literal", ""),
                                ("numeric_value__isnull", True),
                                ("text_value", ""),
                                ("unit__isnull", True),
                                ("value_type", "coded"),
                                models.Q(("coded_value", ""), _negated=True),
                            ),
                            models.Q(
                                ("coded_value", ""),
                                ("numeric_literal", ""),
                                ("numeric_value__isnull", True),
                                ("unit__isnull", True),
                                ("value_type", "text"),
                                models.Q(("text_value", ""), _negated=True),
                            ),
                            _connector="OR",
                        ),
                    ),
                    _connector="OR",
                ),
                name="lab_observation_typed_value",
            ),
        ),
        migrations.AddConstraint(
            model_name="labobservation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("reference_rule__isnull", False),
                        ("reference_status", "matched"),
                    ),
                    models.Q(
                        ("reference_rule__isnull", True),
                        (
                            "reference_status__in",
                            ["missing", "ambiguous", "not_applicable"],
                        ),
                    ),
                    _connector="OR",
                ),
                name="lab_observation_reference",
            ),
        ),
    ]
