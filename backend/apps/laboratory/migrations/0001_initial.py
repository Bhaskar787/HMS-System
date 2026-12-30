import django.contrib.postgres.constraints
import django.contrib.postgres.fields.ranges
import django.core.validators
import django.db.models.deletion
import uuid
from django.conf import settings
from django.contrib.postgres.operations import BtreeGistExtension
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ("core", "0006_securityauditevent_audit_facility_time_idx"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        BtreeGistExtension(),
        migrations.CreateModel(
            name="LabCategory",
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
                    "code",
                    models.CharField(
                        max_length=32,
                        validators=[
                            django.core.validators.RegexValidator(
                                "^[A-Z0-9][A-Z0-9_-]{0,31}$",
                                "Use up to 32 ASCII letters, digits, underscores or hyphens.",
                            )
                        ],
                    ),
                ),
                ("revision", models.PositiveIntegerField(default=1)),
                ("name", models.CharField(max_length=120)),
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
                        on_delete=django.db.models.deletion.PROTECT, to="core.facility"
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
                "ordering": ["code"],
                "abstract": False,
            },
        ),
        migrations.CreateModel(
            name="LabTest",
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
                    "code",
                    models.CharField(
                        max_length=32,
                        validators=[
                            django.core.validators.RegexValidator(
                                "^[A-Z0-9][A-Z0-9_-]{0,31}$",
                                "Use up to 32 ASCII letters, digits, underscores or hyphens.",
                            )
                        ],
                    ),
                ),
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("single", "Individual test"),
                            ("panel", "Flat panel"),
                        ],
                        max_length=6,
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
                    "facility",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, to="core.facility"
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
                "ordering": ["code"],
                "abstract": False,
            },
        ),
        migrations.CreateModel(
            name="LabTestVersion",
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
                ("name", models.CharField(max_length=160)),
                (
                    "method",
                    models.CharField(
                        blank=True,
                        max_length=32,
                        validators=[
                            django.core.validators.RegexValidator(
                                "^[A-Z0-9][A-Z0-9_-]{0,31}$",
                                "Use up to 32 ASCII letters, digits, underscores or hyphens.",
                            )
                        ],
                    ),
                ),
                ("instructions", models.CharField(blank=True, max_length=1000)),
                ("draft_contributors", models.JSONField(default=list, editable=False)),
                ("effective_from", models.DateField(blank=True, null=True)),
                ("effective_until", models.DateField(blank=True, null=True)),
                ("published_at", models.DateTimeField(blank=True, null=True)),
                ("retired_at", models.DateTimeField(blank=True, null=True)),
                ("retirement_reason", models.CharField(blank=True, max_length=32)),
                (
                    "category",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        to="laboratory.labcategory",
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
                    "department",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        to="core.department",
                    ),
                ),
                (
                    "published_by",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "retired_by",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "test",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="versions",
                        to="laboratory.labtest",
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
            name="LabSpecimenRequirement",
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
                    "code",
                    models.CharField(
                        max_length=32,
                        validators=[
                            django.core.validators.RegexValidator(
                                "^[A-Z0-9][A-Z0-9_-]{0,31}$",
                                "Use up to 32 ASCII letters, digits, underscores or hyphens.",
                            )
                        ],
                    ),
                ),
                (
                    "specimen_type",
                    models.CharField(
                        max_length=32,
                        validators=[
                            django.core.validators.RegexValidator(
                                "^[A-Z0-9][A-Z0-9_-]{0,31}$",
                                "Use up to 32 ASCII letters, digits, underscores or hyphens.",
                            )
                        ],
                    ),
                ),
                (
                    "container_type",
                    models.CharField(
                        max_length=32,
                        validators=[
                            django.core.validators.RegexValidator(
                                "^[A-Z0-9][A-Z0-9_-]{0,31}$",
                                "Use up to 32 ASCII letters, digits, underscores or hyphens.",
                            )
                        ],
                    ),
                ),
                (
                    "method",
                    models.CharField(
                        blank=True,
                        max_length=32,
                        validators=[
                            django.core.validators.RegexValidator(
                                "^[A-Z0-9][A-Z0-9_-]{0,31}$",
                                "Use up to 32 ASCII letters, digits, underscores or hyphens.",
                            )
                        ],
                    ),
                ),
                ("instructions", models.CharField(blank=True, max_length=1000)),
                ("required", models.BooleanField(default=True)),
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
                        related_name="specimen_requirements",
                        to="laboratory.labtestversion",
                    ),
                ),
            ],
            options={
                "ordering": ["code"],
            },
        ),
        migrations.CreateModel(
            name="LabParameter",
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
                    "code",
                    models.CharField(
                        max_length=32,
                        validators=[
                            django.core.validators.RegexValidator(
                                "^[A-Z0-9][A-Z0-9_-]{0,31}$",
                                "Use up to 32 ASCII letters, digits, underscores or hyphens.",
                            )
                        ],
                    ),
                ),
                ("name", models.CharField(max_length=120)),
                ("position", models.PositiveIntegerField()),
                ("required", models.BooleanField(default=True)),
                (
                    "value_type",
                    models.CharField(
                        choices=[
                            ("decimal", "Decimal"),
                            ("coded", "Coded qualitative"),
                            ("text", "Text"),
                        ],
                        max_length=7,
                    ),
                ),
                ("precision", models.PositiveSmallIntegerField(blank=True, null=True)),
                ("allowed_values", models.JSONField(blank=True, default=list)),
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
                        related_name="parameters",
                        to="laboratory.labtestversion",
                    ),
                ),
            ],
            options={
                "ordering": ["position"],
            },
        ),
        migrations.CreateModel(
            name="LabPanelMember",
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
                ("position", models.PositiveIntegerField()),
                ("required", models.BooleanField(default=True)),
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
                    "member_version",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="laboratory.labtestversion",
                    ),
                ),
                (
                    "version",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="members",
                        to="laboratory.labtestversion",
                    ),
                ),
            ],
            options={
                "ordering": ["position"],
            },
        ),
        migrations.CreateModel(
            name="LabUnit",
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
                    "code",
                    models.CharField(
                        max_length=32,
                        validators=[
                            django.core.validators.RegexValidator(
                                "^[A-Z0-9][A-Z0-9_-]{0,31}$",
                                "Use up to 32 ASCII letters, digits, underscores or hyphens.",
                            )
                        ],
                    ),
                ),
                ("revision", models.PositiveIntegerField(default=1)),
                ("symbol", models.CharField(max_length=40)),
                ("standard_code", models.CharField(blank=True, max_length=64)),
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
                        on_delete=django.db.models.deletion.PROTECT, to="core.facility"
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
                "ordering": ["code"],
                "abstract": False,
            },
        ),
        migrations.CreateModel(
            name="LabReferenceRule",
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
                            ("reference", "Reference interval"),
                            ("critical", "Critical decision limits"),
                        ],
                        max_length=9,
                    ),
                ),
                (
                    "method",
                    models.CharField(
                        blank=True,
                        max_length=32,
                        validators=[
                            django.core.validators.RegexValidator(
                                "^[A-Z0-9][A-Z0-9_-]{0,31}$",
                                "Use up to 32 ASCII letters, digits, underscores or hyphens.",
                            )
                        ],
                    ),
                ),
                ("effective_from", models.DateField()),
                ("effective_until", models.DateField(blank=True, null=True)),
                (
                    "lower",
                    models.DecimalField(
                        blank=True, decimal_places=8, max_digits=20, null=True
                    ),
                ),
                (
                    "upper",
                    models.DecimalField(
                        blank=True, decimal_places=8, max_digits=20, null=True
                    ),
                ),
                ("lower_inclusive", models.BooleanField(default=True)),
                ("upper_inclusive", models.BooleanField(default=True)),
                ("coded_values", models.JSONField(blank=True, default=list)),
                ("provenance", models.CharField(max_length=250)),
                ("approved_at", models.DateTimeField(blank=True, null=True)),
                (
                    "approved_by",
                    models.ForeignKey(
                        null=True,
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
                    "parameter",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        to="laboratory.labparameter",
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
                    "specimen",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        to="laboratory.labspecimenrequirement",
                    ),
                ),
                (
                    "version",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="reference_rules",
                        to="laboratory.labtestversion",
                    ),
                ),
                (
                    "unit",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        to="laboratory.labunit",
                    ),
                ),
            ],
            options={
                "ordering": [
                    "parameter__code",
                    "specimen__code",
                    "kind",
                    "effective_from",
                    "id",
                ],
            },
        ),
        migrations.AddField(
            model_name="labparameter",
            name="unit",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                to="laboratory.labunit",
            ),
        ),
        migrations.AddConstraint(
            model_name="labcategory",
            constraint=models.UniqueConstraint(
                fields=("facility", "code"), name="lab_labcategory_scope_code"
            ),
        ),
        migrations.AddConstraint(
            model_name="labcategory",
            constraint=models.CheckConstraint(
                condition=models.Q(("code__regex", "^[A-Z0-9][A-Z0-9_-]{0,31}$")),
                name="lab_labcategory_code_format",
            ),
        ),
        migrations.AddConstraint(
            model_name="labtest",
            constraint=models.UniqueConstraint(
                fields=("facility", "code"), name="lab_labtest_scope_code"
            ),
        ),
        migrations.AddConstraint(
            model_name="labtest",
            constraint=models.CheckConstraint(
                condition=models.Q(("code__regex", "^[A-Z0-9][A-Z0-9_-]{0,31}$")),
                name="lab_labtest_code_format",
            ),
        ),
        migrations.AddConstraint(
            model_name="labtest",
            constraint=models.CheckConstraint(
                condition=models.Q(("kind__in", ["single", "panel"])),
                name="lab_test_kind",
            ),
        ),
        migrations.AddConstraint(
            model_name="labtestversion",
            constraint=models.UniqueConstraint(
                fields=("test", "number"), name="lab_test_version_number"
            ),
        ),
        migrations.AddConstraint(
            model_name="labtestversion",
            constraint=models.CheckConstraint(
                condition=models.Q(("number__gte", 1), ("revision__gte", 1)),
                name="lab_positive_version",
            ),
        ),
        migrations.AddConstraint(
            model_name="labtestversion",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("effective_from__isnull", True),
                        ("effective_until__isnull", True),
                        ("published_at__isnull", True),
                        ("published_by__isnull", True),
                        ("retired_at__isnull", True),
                    ),
                    models.Q(
                        ("effective_from__isnull", False),
                        ("published_at__isnull", False),
                        ("published_by__isnull", False),
                    ),
                    _connector="OR",
                ),
                name="lab_publication_metadata",
            ),
        ),
        migrations.AddConstraint(
            model_name="labtestversion",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("retired_at__isnull", True),
                        ("retired_by__isnull", True),
                        ("retirement_reason", ""),
                    ),
                    models.Q(
                        ("effective_until__isnull", False),
                        ("retired_at__isnull", False),
                        ("retired_by__isnull", False),
                        models.Q(("retirement_reason", ""), _negated=True),
                    ),
                    _connector="OR",
                ),
                name="lab_retirement_metadata",
            ),
        ),
        migrations.AddConstraint(
            model_name="labtestversion",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("effective_until__isnull", True),
                    ("effective_until__gt", models.F("effective_from")),
                    models.Q(
                        ("effective_until", models.F("effective_from")),
                        ("retired_at__isnull", False),
                    ),
                    _connector="OR",
                ),
                name="lab_version_effective_dates",
            ),
        ),
        migrations.AddConstraint(
            model_name="labtestversion",
            constraint=django.contrib.postgres.constraints.ExclusionConstraint(
                condition=models.Q(("published_at__isnull", False)),
                expressions=[
                    ("test", "="),
                    (
                        models.Func(
                            "effective_from",
                            "effective_until",
                            function="DATERANGE",
                            output_field=django.contrib.postgres.fields.ranges.DateRangeField(),
                        ),
                        "&&",
                    ),
                ],
                name="lab_test_effective_exclusion",
            ),
        ),
        migrations.AddConstraint(
            model_name="labspecimenrequirement",
            constraint=models.UniqueConstraint(
                fields=("version", "code"), name="lab_requirement_unique_code"
            ),
        ),
        migrations.AddConstraint(
            model_name="labspecimenrequirement",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("code__regex", "^[A-Z0-9][A-Z0-9_-]{0,31}$"),
                    ("container_type__regex", "^[A-Z0-9][A-Z0-9_-]{0,31}$"),
                    ("specimen_type__regex", "^[A-Z0-9][A-Z0-9_-]{0,31}$"),
                ),
                name="lab_requirement_codes",
            ),
        ),
        migrations.AddConstraint(
            model_name="labpanelmember",
            constraint=models.UniqueConstraint(
                fields=("version", "member_version"), name="lab_panel_unique_member"
            ),
        ),
        migrations.AddConstraint(
            model_name="labpanelmember",
            constraint=models.UniqueConstraint(
                fields=("version", "position"), name="lab_panel_unique_position"
            ),
        ),
        migrations.AddConstraint(
            model_name="labpanelmember",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("version", models.F("member_version")), _negated=True
                ),
                name="lab_panel_no_self",
            ),
        ),
        migrations.AddConstraint(
            model_name="labunit",
            constraint=models.UniqueConstraint(
                fields=("facility", "code"), name="lab_labunit_scope_code"
            ),
        ),
        migrations.AddConstraint(
            model_name="labunit",
            constraint=models.CheckConstraint(
                condition=models.Q(("code__regex", "^[A-Z0-9][A-Z0-9_-]{0,31}$")),
                name="lab_labunit_code_format",
            ),
        ),
        migrations.AddConstraint(
            model_name="labreferencerule",
            constraint=models.CheckConstraint(
                condition=models.Q(("kind__in", ["reference", "critical"])),
                name="lab_reference_kind",
            ),
        ),
        migrations.AddConstraint(
            model_name="labreferencerule",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("effective_until__isnull", True),
                    ("effective_until__gt", models.F("effective_from")),
                    _connector="OR",
                ),
                name="lab_reference_dates",
            ),
        ),
        migrations.AddConstraint(
            model_name="labreferencerule",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("lower__isnull", True),
                    ("upper__isnull", True),
                    ("lower__lte", models.F("upper")),
                    _connector="OR",
                ),
                name="lab_reference_bounds",
            ),
        ),
        migrations.AddConstraint(
            model_name="labreferencerule",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("approved_at__isnull", True), ("approved_by__isnull", True)
                    ),
                    models.Q(
                        ("approved_at__isnull", False), ("approved_by__isnull", False)
                    ),
                    _connector="OR",
                ),
                name="lab_reference_approval",
            ),
        ),
        migrations.AddConstraint(
            model_name="labparameter",
            constraint=models.UniqueConstraint(
                fields=("version", "code"), name="lab_parameter_unique_code"
            ),
        ),
        migrations.AddConstraint(
            model_name="labparameter",
            constraint=models.UniqueConstraint(
                fields=("version", "position"), name="lab_parameter_unique_position"
            ),
        ),
        migrations.AddConstraint(
            model_name="labparameter",
            constraint=models.CheckConstraint(
                condition=models.Q(("code__regex", "^[A-Z0-9][A-Z0-9_-]{0,31}$")),
                name="lab_parameter_code_format",
            ),
        ),
        migrations.AddConstraint(
            model_name="labparameter",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("allowed_values", []),
                        ("precision__isnull", False),
                        ("precision__lte", 8),
                        ("value_type", "decimal"),
                    ),
                    models.Q(
                        ("precision__isnull", True),
                        ("unit__isnull", True),
                        ("value_type__in", ["coded", "text"]),
                    ),
                    _connector="OR",
                ),
                name="lab_parameter_value_shape",
            ),
        ),
    ]
