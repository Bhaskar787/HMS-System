import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0006_securityauditevent_audit_facility_time_idx"),
        ("identity", "0014_rolepermissionchange_role_change_time_idx_and_more"),
        ("laboratory", "0006_specimen_guards"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="labcommandreceipt",
            name="lab_command_specimen_event",
        ),
        migrations.RemoveConstraint(
            model_name="labspecimen",
            name="lab_specimen_initial_status",
        ),
        migrations.RemoveConstraint(
            model_name="labspecimenassignment",
            name="lab_specimen_requirement_slot",
        ),
        migrations.RemoveConstraint(
            model_name="labspecimenevent",
            name="lab_specimen_event_one_initial",
        ),
        migrations.RemoveConstraint(
            model_name="labspecimenevent",
            name="lab_specimen_event_kind_reason",
        ),
        migrations.AddField(
            model_name="labspecimenassignment",
            name="deactivated_by",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="deactivated_assignments",
                to="laboratory.labspecimenevent",
            ),
        ),
        migrations.AddField(
            model_name="labspecimenassignment",
            name="replaces",
            field=models.OneToOneField(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="replacement",
                to="laboratory.labspecimenassignment",
            ),
        ),
        migrations.AddField(
            model_name="labspecimenevent",
            name="location",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="core.department",
            ),
        ),
        migrations.AddField(
            model_name="labspecimenevent",
            name="new_status",
            field=models.CharField(
                blank=True,
                choices=[
                    ("collected", "Collected"),
                    ("received", "Received"),
                    ("accepted", "Accepted"),
                    ("rejected", "Rejected"),
                    ("invalidated", "Invalidated"),
                ],
                max_length=12,
            ),
        ),
        migrations.AddField(
            model_name="labspecimenevent",
            name="previous_status",
            field=models.CharField(
                blank=True,
                choices=[
                    ("collected", "Collected"),
                    ("received", "Received"),
                    ("accepted", "Accepted"),
                    ("rejected", "Rejected"),
                    ("invalidated", "Invalidated"),
                ],
                max_length=12,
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
                    ("receive", "Receive specimen"),
                    ("accept", "Accept specimen"),
                    ("reject", "Reject specimen"),
                    ("invalidate", "Invalidate specimen"),
                    ("recollect", "Request specimen recollection"),
                ],
                max_length=24,
            ),
        ),
        migrations.AlterField(
            model_name="labspecimen",
            name="status",
            field=models.CharField(
                choices=[
                    ("collected", "Collected"),
                    ("received", "Received"),
                    ("accepted", "Accepted"),
                    ("rejected", "Rejected"),
                    ("invalidated", "Invalidated"),
                ],
                default="collected",
                editable=False,
                max_length=12,
            ),
        ),
        migrations.AlterField(
            model_name="labspecimenevent",
            name="kind",
            field=models.CharField(
                choices=[
                    ("collected", "Collected"),
                    ("label_issued", "Label issued"),
                    ("label_reprinted", "Label reprinted"),
                    ("received", "Received"),
                    ("accepted", "Accepted"),
                    ("rejected", "Rejected"),
                    ("invalidated", "Invalidated"),
                    ("recollection_requested", "Recollection requested"),
                ],
                max_length=24,
            ),
        ),
        migrations.AlterField(
            model_name="labspecimenevent",
            name="reason",
            field=models.CharField(blank=True, max_length=32),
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
                        (
                            "command__in",
                            [
                                "collect",
                                "label",
                                "reprint",
                                "receive",
                                "accept",
                                "reject",
                                "invalidate",
                                "recollect",
                            ],
                        ),
                        ("specimen_event__isnull", False),
                    ),
                    _connector="OR",
                ),
                name="lab_command_specimen_event",
            ),
        ),
        migrations.AddConstraint(
            model_name="labspecimen",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("revision__gte", 1),
                    (
                        "status__in",
                        [
                            "collected",
                            "received",
                            "accepted",
                            "rejected",
                            "invalidated",
                        ],
                    ),
                ),
                name="lab_specimen_status",
            ),
        ),
        migrations.AddConstraint(
            model_name="labspecimenassignment",
            constraint=models.UniqueConstraint(
                condition=models.Q(("deactivated_by__isnull", True)),
                fields=("ordered_test", "requirement"),
                name="lab_specimen_active_slot",
            ),
        ),
        migrations.AddConstraint(
            model_name="labspecimenevent",
            constraint=models.UniqueConstraint(
                condition=models.Q(
                    (
                        "kind__in",
                        [
                            "collected",
                            "label_issued",
                            "received",
                            "accepted",
                            "rejected",
                            "invalidated",
                            "recollection_requested",
                        ],
                    )
                ),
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
                    models.Q(
                        (
                            "kind__in",
                            ["received", "accepted", "recollection_requested"],
                        ),
                        ("reason", ""),
                        ("sequence__gte", 2),
                    ),
                    models.Q(
                        ("kind", "rejected"),
                        (
                            "reason__in",
                            ["synthetic_rejection", "synthetic_identity_hold"],
                        ),
                        ("sequence__gte", 3),
                    ),
                    models.Q(
                        ("kind", "invalidated"),
                        (
                            "reason__in",
                            ["synthetic_invalidation", "synthetic_identity_hold"],
                        ),
                        ("sequence__gte", 4),
                    ),
                    _connector="OR",
                ),
                name="lab_specimen_event_kind_reason",
            ),
        ),
    ]
