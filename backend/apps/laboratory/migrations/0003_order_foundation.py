import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0006_securityauditevent_audit_facility_time_idx"),
        ("identity", "0014_rolepermissionchange_role_change_time_idx_and_more"),
        ("laboratory", "0002_catalogue_guards"),
        ("patients", "0009_patientdepartmentaccessrequest_and_more"),
        ("portal", "0006_patientaccount_contact_reverification_required"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="LabOrder",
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
                    "priority",
                    models.CharField(
                        choices=[("routine", "Routine"), ("urgent", "Urgent")],
                        default="routine",
                        max_length=8,
                    ),
                ),
                ("clinical_context", models.CharField(blank=True, max_length=280)),
                (
                    "source",
                    models.CharField(
                        choices=[("synthetic", "Synthetic standalone")],
                        default="synthetic",
                        editable=False,
                        max_length=12,
                    ),
                ),
                (
                    "source_request_id",
                    models.UUIDField(default=uuid.uuid4, editable=False),
                ),
                (
                    "encounter_reference",
                    models.CharField(blank=True, editable=False, max_length=120),
                ),
                (
                    "emr_request_reference",
                    models.CharField(blank=True, editable=False, max_length=120),
                ),
                (
                    "accession",
                    models.CharField(editable=False, max_length=40, unique=True),
                ),
                ("accession_sequence", models.PositiveBigIntegerField(editable=False)),
                ("requested_at", models.DateTimeField(editable=False)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("submitted", "Submitted"),
                            ("cancellation_requested", "Cancellation requested"),
                            ("cancelled", "Cancelled"),
                        ],
                        default="submitted",
                        max_length=24,
                    ),
                ),
                ("revision", models.PositiveIntegerField(default=1)),
                (
                    "cancellation_reason",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("no_longer_needed", "No longer needed"),
                            ("entered_in_error", "Entered in error"),
                            ("duplicate_request", "Duplicate request"),
                        ],
                        max_length=24,
                    ),
                ),
                ("cancellation_requested_at", models.DateTimeField(null=True)),
                ("cancelled_at", models.DateTimeField(null=True)),
                (
                    "cancellation_requested_by",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "cancelled_by",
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
                    "facility",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="core.facility",
                    ),
                ),
                (
                    "ordering_practitioner",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="identity.practitionerprofile",
                    ),
                ),
                (
                    "patient",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="patients.patient",
                    ),
                ),
                (
                    "performing_department",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="core.department",
                    ),
                ),
                (
                    "placed_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "requesting_department",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="core.department",
                    ),
                ),
                (
                    "synthetic_provenance",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="portal.syntheticportalprovenance",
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
                "ordering": ["-requested_at", "-id"],
            },
        ),
        migrations.CreateModel(
            name="LabCommandReceipt",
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
                    "command",
                    models.CharField(
                        choices=[
                            ("submit", "Submit"),
                            ("request_cancellation", "Request cancellation"),
                            ("cancel", "Cancel"),
                        ],
                        max_length=24,
                    ),
                ),
                ("key", models.CharField(max_length=128)),
                ("fingerprint", models.CharField(max_length=64)),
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
                    "facility",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="core.facility",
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
                    "order",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="command_receipts",
                        to="laboratory.laborder",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="LabOrderedTest",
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
                            ("panel", "Panel group"),
                            ("test", "Result-bearing test"),
                        ],
                        max_length=5,
                    ),
                ),
                ("position", models.PositiveIntegerField()),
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
                    "order",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="items",
                        to="laboratory.laborder",
                    ),
                ),
                (
                    "panel_member",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="laboratory.labpanelmember",
                    ),
                ),
                (
                    "parent",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="selected_members",
                        to="laboratory.laborderedtest",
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
                "ordering": ["position"],
            },
        ),
        migrations.AddIndex(
            model_name="laborder",
            index=models.Index(
                fields=["facility", "performing_department", "status", "-requested_at"],
                name="lab_order_worklist",
            ),
        ),
        migrations.AddIndex(
            model_name="laborder",
            index=models.Index(
                fields=["facility", "ordering_practitioner", "-requested_at"],
                name="lab_order_clinical",
            ),
        ),
        migrations.AddConstraint(
            model_name="laborder",
            constraint=models.UniqueConstraint(
                fields=("facility", "accession_sequence"),
                name="lab_order_facility_sequence",
            ),
        ),
        migrations.AddConstraint(
            model_name="laborder",
            constraint=models.UniqueConstraint(
                fields=("facility", "source", "source_request_id"),
                name="lab_order_source_request",
            ),
        ),
        migrations.AddConstraint(
            model_name="laborder",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("accession_sequence__gte", 1), ("revision__gte", 1)
                ),
                name="lab_order_positive_identity",
            ),
        ),
        migrations.AddConstraint(
            model_name="laborder",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("emr_request_reference", ""),
                    ("encounter_reference", ""),
                    ("source", "synthetic"),
                ),
                name="lab_order_synthetic_source",
            ),
        ),
        migrations.AddConstraint(
            model_name="laborder",
            constraint=models.CheckConstraint(
                condition=models.Q(("priority__in", ["routine", "urgent"])),
                name="lab_order_priority",
            ),
        ),
        migrations.AddConstraint(
            model_name="laborder",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("cancellation_reason", ""),
                        ("cancellation_requested_at__isnull", True),
                        ("cancellation_requested_by__isnull", True),
                        ("cancelled_at__isnull", True),
                        ("cancelled_by__isnull", True),
                        ("revision", 1),
                        ("status", "submitted"),
                    ),
                    models.Q(
                        ("cancellation_requested_at__isnull", False),
                        ("cancellation_requested_by__isnull", False),
                        ("cancelled_at__isnull", True),
                        ("cancelled_by__isnull", True),
                        ("revision", 2),
                        ("status", "cancellation_requested"),
                        models.Q(("cancellation_reason", ""), _negated=True),
                    ),
                    models.Q(
                        ("cancellation_requested_at__isnull", False),
                        ("cancellation_requested_by__isnull", False),
                        ("cancelled_at__isnull", False),
                        ("cancelled_by__isnull", False),
                        ("revision", 3),
                        ("status", "cancelled"),
                        models.Q(("cancellation_reason", ""), _negated=True),
                    ),
                    _connector="OR",
                ),
                name="lab_order_cancellation_state",
            ),
        ),
        migrations.AddConstraint(
            model_name="labcommandreceipt",
            constraint=models.UniqueConstraint(
                fields=("facility", "actor", "command", "key"),
                name="lab_command_idempotency",
            ),
        ),
        migrations.AddConstraint(
            model_name="laborderedtest",
            constraint=models.UniqueConstraint(
                fields=("order", "position"), name="lab_order_item_position"
            ),
        ),
        migrations.AddConstraint(
            model_name="laborderedtest",
            constraint=models.UniqueConstraint(
                fields=("parent", "panel_member"), name="lab_order_selected_member"
            ),
        ),
        migrations.AddConstraint(
            model_name="laborderedtest",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("kind", "panel"),
                        ("panel_member__isnull", True),
                        ("parent__isnull", True),
                    ),
                    models.Q(
                        ("kind", "test"),
                        ("panel_member__isnull", True),
                        ("parent__isnull", True),
                    ),
                    models.Q(
                        ("kind", "test"),
                        ("panel_member__isnull", False),
                        ("parent__isnull", False),
                    ),
                    _connector="OR",
                ),
                name="lab_order_item_kind_parent",
            ),
        ),
        migrations.AddConstraint(
            model_name="laborderedtest",
            constraint=models.CheckConstraint(
                condition=models.Q(("parent", models.F("id")), _negated=True),
                name="lab_order_item_no_self",
            ),
        ),
    ]
