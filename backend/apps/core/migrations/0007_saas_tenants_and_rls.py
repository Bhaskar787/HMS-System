import uuid
import django.core.validators
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.db.models import Q


DEFAULT_PLANS = [
    ("starter", "Starter (Outpatient Core)", 1, 40, ["P1"]),
    ("growth", "Growth (Outpatient + Inpatient)", 3, 250, ["P1", "P2"]),
    ("enterprise", "Enterprise (Full Hospital Suite)", 25, 5000, ["P1", "P2", "P3", "P4"]),
]


def seed_default_tenant_and_backfill(apps, schema_editor):
    SubscriptionPlan = apps.get_model("core", "SubscriptionPlan")
    Tenant = apps.get_model("core", "Tenant")
    Facility = apps.get_model("core", "Facility")
    Department = apps.get_model("core", "Department")
    SecurityAuditEvent = apps.get_model("core", "SecurityAuditEvent")
    Module = apps.get_model("core", "Module")
    TenantModuleEntitlement = apps.get_model("core", "TenantModuleEntitlement")

    plans_by_code = {}
    for code, name, max_fac, max_staff, phases in DEFAULT_PLANS:
        plan, _ = SubscriptionPlan.objects.update_or_create(
            code=code,
            defaults={
                "name": name,
                "max_facilities": max_fac,
                "max_staff": max_staff,
                "allowed_phases": phases,
                "is_active": True,
            },
        )
        plans_by_code[code] = plan

    tenant, _ = Tenant.objects.get_or_create(
        slug="default",
        defaults={
            "name": "Default Hospital Group",
            "plan": plans_by_code["enterprise"],
            "status": "active",
            "default_group_code": "A01",
            "country_settings": {
                "currency": "NPR",
                "calendar": "BS/AD",
                "fiscal_year_start_month": 4,
                "timezone": "Asia/Kathmandu",
            },
        },
    )
    Facility.objects.filter(tenant__isnull=True).update(tenant=tenant)
    for dept in Department.objects.select_related("facility").filter(tenant__isnull=True):
        dept.tenant_id = dept.facility.tenant_id
        dept.save(update_fields=["tenant"])
    for event in SecurityAuditEvent.objects.select_related("facility").filter(
        tenant__isnull=True, facility__isnull=False
    ):
        SecurityAuditEvent.objects.filter(pk=event.pk).update(tenant_id=event.facility.tenant_id)
    for mod in Module.objects.all():
        TenantModuleEntitlement.objects.get_or_create(
            tenant=tenant,
            module=mod,
            defaults={"is_entitled": True},
        )


def apply_core_rls(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        for table in ("core_facility", "core_department"):
            policy = f"{table}_tenant_rls"
            cursor.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
            cursor.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")
            cursor.execute(f"DROP POLICY IF EXISTS {policy} ON {table};")
            cursor.execute(
                f"""
                CREATE POLICY {policy} ON {table}
                  USING (
                    NULLIF(current_setting('app.current_tenant_id', true), '') IS NULL
                    OR tenant_id::text = current_setting('app.current_tenant_id', true)
                  )
                  WITH CHECK (
                    NULLIF(current_setting('app.current_tenant_id', true), '') IS NULL
                    OR tenant_id::text = current_setting('app.current_tenant_id', true)
                  );
                """
            )


def remove_core_rls(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        for table in ("core_facility", "core_department"):
            policy = f"{table}_tenant_rls"
            cursor.execute(f"DROP POLICY IF EXISTS {policy} ON {table};")
            cursor.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0006_securityauditevent_audit_facility_time_idx"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="SubscriptionPlan",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("code", models.CharField(max_length=32, unique=True)),
                ("name", models.CharField(max_length=120)),
                ("max_facilities", models.PositiveIntegerField(default=1)),
                ("max_staff", models.PositiveIntegerField(default=50)),
                ("allowed_phases", models.JSONField(default=list)),
                ("is_active", models.BooleanField(default=True)),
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
            ],
            options={"ordering": ["max_facilities", "code"]},
        ),
        migrations.CreateModel(
            name="Tenant",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("slug", models.SlugField(max_length=60, unique=True)),
                ("name", models.CharField(max_length=200)),
                (
                    "status",
                    models.CharField(
                        choices=[("active", "Active"), ("trial", "Trial"), ("suspended", "Suspended")],
                        default="active",
                        max_length=16,
                    ),
                ),
                (
                    "default_group_code",
                    models.CharField(
                        default="A01",
                        max_length=10,
                        validators=[
                            django.core.validators.RegexValidator(
                                "^[A-Z][0-9]{2}$", "Use one capital letter and two digits, e.g. A01."
                            )
                        ],
                    ),
                ),
                ("country_settings", models.JSONField(default=dict)),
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
                    "plan",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="tenants",
                        to="core.subscriptionplan",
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
            options={"ordering": ["slug"]},
        ),
        migrations.CreateModel(
            name="TenantModuleEntitlement",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("is_entitled", models.BooleanField(default=True)),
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
                    "module",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="tenant_entitlements",
                        to="core.module",
                    ),
                ),
                (
                    "tenant",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="module_entitlements",
                        to="core.tenant",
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
            options={"ordering": ["module__sort_order"]},
        ),
        migrations.AddConstraint(
            model_name="tenantmoduleentitlement",
            constraint=models.UniqueConstraint(fields=("tenant", "module"), name="uniq_tenant_module_entitlement"),
        ),
        migrations.AddField(
            model_name="facility",
            name="tenant",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="facilities",
                to="core.tenant",
            ),
        ),
        migrations.AddField(
            model_name="department",
            name="tenant",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="departments",
                to="core.tenant",
            ),
        ),
        migrations.AddField(
            model_name="securityauditevent",
            name="tenant",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="security_audit_events",
                to="core.tenant",
            ),
        ),
        migrations.RunPython(seed_default_tenant_and_backfill, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="facility",
            name="tenant",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="facilities",
                to="core.tenant",
            ),
        ),
        migrations.AlterField(
            model_name="department",
            name="tenant",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="departments",
                to="core.tenant",
            ),
        ),
        migrations.RunPython(apply_core_rls, remove_core_rls),
    ]
