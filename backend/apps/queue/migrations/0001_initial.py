import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ("core", "0004_security_audit_events"),
        ("identity", "0008_active_role_assignment_constraints"),
        ("patients", "0004_patient_uuid_primary_key"),
        ("scheduling", "0009_doctorschedule_session_type"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="WalkInTicket",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("session_date", models.DateField()),
                ("session_start_at", models.DateTimeField()),
                ("session_end_at", models.DateTimeField()),
                ("room", models.CharField(blank=True, max_length=40)),
                (
                    "token_number",
                    models.PositiveSmallIntegerField(
                        help_text="1 for W-001; counts per session per day"
                    ),
                ),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("issued", "Issued (future day, not arrived yet)"),
                            ("waiting", "Waiting (arrived)"),
                            ("called", "Called by the doctor"),
                            ("in_consultation", "In consultation"),
                            ("completed", "Completed"),
                            ("cancelled", "Cancelled"),
                            ("no_show", "No-show"),
                        ],
                        max_length=20,
                    ),
                ),
                (
                    "priority_reason",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("", "None"),
                            ("elderly", "Elderly"),
                            ("disabled", "Disabled"),
                            ("pregnant", "Pregnant"),
                        ],
                        default="",
                        max_length=10,
                    ),
                ),
                (
                    "approx_time",
                    models.DateTimeField(
                        help_text="Estimate only: the queue order is what counts"
                    ),
                ),
                (
                    "fee_npr",
                    models.DecimalField(
                        decimal_places=2, help_text="Paid at the counter", max_digits=14
                    ),
                ),
                (
                    "payment_reference",
                    models.CharField(
                        blank=True,
                        help_text="Counter receipt number, if any",
                        max_length=60,
                    ),
                ),
                (
                    "public_code",
                    models.CharField(
                        editable=False,
                        help_text="Secret code for the ticket's QR / status link (used later)",
                        max_length=24,
                        unique=True,
                    ),
                ),
                ("arrived_at", models.DateTimeField(blank=True, null=True)),
                ("cancelled_at", models.DateTimeField(blank=True, null=True)),
                ("cancel_reason", models.CharField(blank=True, max_length=200)),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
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
                    "patient",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="walk_in_tickets",
                        to="patients.patient",
                    ),
                ),
                (
                    "practitioner",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="walk_in_tickets",
                        to="identity.practitionerprofile",
                    ),
                ),
                (
                    "schedule",
                    models.ForeignKey(
                        help_text="The walk-in session this ticket belongs to",
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="walk_in_tickets",
                        to="scheduling.doctorschedule",
                    ),
                ),
                (
                    "updated_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "ordering": ["session_date", "session_start_at", "token_number"],
                "indexes": [
                    models.Index(
                        fields=["practitioner", "session_date", "status"],
                        name="queue_walki_practit_6be91e_idx",
                    )
                ],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("schedule", "session_date", "token_number"),
                        name="walkin_one_token_number_per_session_day",
                        violation_error_message="This token number is already used in this session.",
                    ),
                    models.UniqueConstraint(
                        condition=models.Q(
                            (
                                "status__in",
                                ["issued", "waiting", "called", "in_consultation"],
                            )
                        ),
                        fields=("patient", "practitioner", "session_date"),
                        name="walkin_one_active_ticket_per_patient_doctor_day",
                        violation_error_message="Patient already has a walk-in ticket with this doctor on this day.",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("token_number__gte", 1)),
                        name="walkin_token_number_positive",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("fee_npr__gte", 0)),
                        name="walkin_fee_not_negative",
                    ),
                ],
            },
        ),
    ]