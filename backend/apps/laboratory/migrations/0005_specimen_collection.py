import django.core.validators
import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0006_securityauditevent_audit_facility_time_idx"),
        ("identity", "0014_rolepermissionchange_role_change_time_idx_and_more"),
        ("laboratory", "0004_order_guards"),
        ("patients", "0009_patientdepartmentaccessrequest_and_more"),
        ("portal", "0006_patientaccount_contact_reverification_required"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="LabSpecimen",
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
                ("collected_at", models.DateTimeField(editable=False)),
                ("specimen_type", models.CharField(editable=False, max_length=32)),
                ("container_type", models.CharField(editable=False, max_length=32)),
                ("barcode", models.CharField(editable=False, max_length=24)),
                (
                    "status",
                    models.CharField(
                        choices=[("collected", "Collected")],
                        default="collected",
                        editable=False,
                        max_length=12,
                    ),
                ),
                ("revision", models.PositiveIntegerField(default=1, editable=False)),
            ],
            options={
                "ordering": ["-collected_at", "-id"],
            },
        ),
        migrations.CreateModel(
            name="LabSpecimenAssignment",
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
            ],
            options={
                "ordering": ["ordered_test__position", "requirement__code"],
            },
        ),
        migrations.CreateModel(
            name="LabSpecimenEvent",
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
                            ("collected", "Collected"),
                            ("label_issued", "Label issued"),
                            ("label_reprinted", "Label reprinted"),
                        ],
                        max_length=20,
                    ),
                ),
                (
                    "reason",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("damaged_label", "Damaged label"),
                            ("output_failure", "Output failure"),
                            ("replacement_copy", "Replacement copy"),
                        ],
                        max_length=20,
                    ),
                ),
                ("occurred_at", models.DateTimeField(editable=False)),
                ("sequence", models.PositiveIntegerField(editable=False)),
            ],
            options={
                "ordering": ["sequence"],
            },
        ),
        migrations.RemoveConstraint(
            model_name="laborder",
            name="lab_order_cancellation_state",
        ),
        migrations.AddField(
            model_name="labspecimenrequirement",
            name="sharing_group",
            field=models.CharField(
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
        migrations.AlterField(
            model_name="labcommandreceipt",
            name="command",
            field=models.CharField(
                choices=[
                    ("submit", "Submit"),
                    ("request_cancellation", "Request cancellation"),
                    ("cancel", "Cancel"),
                    ("collect", "Collect"),
                    ("label", "Issue specimen label"),
                    ("reprint", "Reprint specimen label"),
                ],
                max_length=24,
            ),
        ),
        migrations.AlterField(
            model_name="laborder",
            name="status",
            field=models.CharField(
                choices=[
                    ("submitted", "Submitted"),
                    ("in_progress", "In progress"),
                    ("cancellation_requested", "Cancellation requested"),
                    ("cancelled", "Cancelled"),
                ],
                default="submitted",
                max_length=24,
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
                        ("cancellation_reason", ""),
                        ("cancellation_requested_at__isnull", True),
                        ("cancellation_requested_by__isnull", True),
                        ("cancelled_at__isnull", True),
                        ("cancelled_by__isnull", True),
                        ("revision__gte", 2),
                        ("status", "in_progress"),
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
            model_name="labspecimenrequirement",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("sharing_group", ""),
                    ("sharing_group__regex", "^[A-Z0-9][A-Z0-9_-]{0,31}$"),
                    _connector="OR",
                ),
                name="lab_requirement_sharing_code",
            ),
        ),
        migrations.AddField(
            model_name="labspecimen",
            name="collection_department",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="core.department",
            ),
        ),
        migrations.AddField(
            model_name="labspecimen",
            name="collector",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="identity.practitionerprofile",
            ),
        ),
        migrations.AddField(
            model_name="labspecimen",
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
            model_name="labspecimen",
            name="order",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="specimens",
                to="laboratory.laborder",
            ),
        ),
        migrations.AddField(
            model_name="labspecimen",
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
        migrations.AddField(
            model_name="labspecimenassignment",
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
            model_name="labspecimenassignment",
            name="ordered_test",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="specimen_assignments",
                to="laboratory.laborderedtest",
            ),
        ),
        migrations.AddField(
            model_name="labspecimenassignment",
            name="requirement",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="assignments",
                to="laboratory.labspecimenrequirement",
            ),
        ),
        migrations.AddField(
            model_name="labspecimenassignment",
            name="specimen",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="assignments",
                to="laboratory.labspecimen",
            ),
        ),
        migrations.AddField(
            model_name="labspecimenassignment",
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
        migrations.AddField(
            model_name="labspecimen",
            name="ordered_tests",
            field=models.ManyToManyField(
                related_name="collected_specimens",
                through="laboratory.LabSpecimenAssignment",
                to="laboratory.laborderedtest",
            ),
        ),
        migrations.AddField(
            model_name="labspecimenevent",
            name="actor",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="labspecimenevent",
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
            model_name="labspecimenevent",
            name="specimen",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="events",
                to="laboratory.labspecimen",
            ),
        ),
        migrations.AddField(
            model_name="labspecimenevent",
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
        migrations.AddField(
            model_name="labcommandreceipt",
            name="specimen_event",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="command_receipts",
                to="laboratory.labspecimenevent",
            ),
        ),
        migrations.AddConstraint(
            model_name="labcommandreceipt",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("command__in", ["submit", "request_cancellation", "cancel"]),
                        ("specimen_event__isnull", True),
                    ),
                    models.Q(
                        ("command__in", ["collect", "label", "reprint"]),
                        ("specimen_event__isnull", False),
                    ),
                    _connector="OR",
                ),
                name="lab_command_specimen_event",
            ),
        ),
        migrations.AddConstraint(
            model_name="labspecimenassignment",
            constraint=models.UniqueConstraint(
                fields=("ordered_test", "requirement"),
                name="lab_specimen_requirement_slot",
            ),
        ),
        migrations.AddConstraint(
            model_name="labspecimen",
            constraint=models.UniqueConstraint(
                fields=("barcode",), name="lab_specimen_barcode_unique"
            ),
        ),
        migrations.AddConstraint(
            model_name="labspecimen",
            constraint=models.CheckConstraint(
                condition=models.Q(("barcode__regex", "^[0-9A-F]{24}$")),
                name="lab_specimen_barcode_shape",
            ),
        ),
        migrations.AddConstraint(
            model_name="labspecimen",
            constraint=models.CheckConstraint(
                condition=models.Q(("revision__gte", 1), ("status", "collected")),
                name="lab_specimen_initial_status",
            ),
        ),
        migrations.AddConstraint(
            model_name="labspecimenevent",
            constraint=models.UniqueConstraint(
                fields=("specimen", "sequence"), name="lab_specimen_event_sequence"
            ),
        ),
        migrations.AddConstraint(
            model_name="labspecimenevent",
            constraint=models.UniqueConstraint(
                condition=models.Q(("kind__in", ["collected", "label_issued"])),
                fields=("specimen", "kind"),
                name="lab_specimen_event_one_initial",
            ),
        ),
        migrations.AddConstraint(
            model_name="labspecimenevent",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("kind", "collected"), ("reason", ""), ("sequence", 1)),
                    models.Q(("kind", "label_issued"), ("reason", ""), ("sequence", 2)),
                    models.Q(
                        ("kind", "label_reprinted"),
                        (
                            "reason__in",
                            ["damaged_label", "output_failure", "replacement_copy"],
                        ),
                        ("sequence__gte", 3),
                    ),
                    _connector="OR",
                ),
                name="lab_specimen_event_kind_reason",
            ),
        ),
    ]
