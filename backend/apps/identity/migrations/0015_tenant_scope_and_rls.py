import django.db.models.deletion
from django.db import migrations, models


def backfill_identity_tenants(apps, schema_editor):
    StaffProfile = apps.get_model("identity", "StaffProfile")
    RoleAssignment = apps.get_model("identity", "RoleAssignment")

    for profile in StaffProfile.objects.select_related("facility").filter(tenant__isnull=True):
        profile.tenant_id = profile.facility.tenant_id
        profile.save(update_fields=["tenant"])

    # RoleAssignmentQuerySet blocks bulk update(), update per row cleanly or via raw SQL if needed.
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            """
            UPDATE identity_roleassignment ra
            SET tenant_id = f.tenant_id
            FROM core_facility f
            WHERE ra.facility_id = f.id AND ra.tenant_id IS NULL
            """
        )


def apply_identity_rls(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        for table in ("identity_staffprofile", "identity_roleassignment"):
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


def remove_identity_rls(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        for table in ("identity_staffprofile", "identity_roleassignment"):
            policy = f"{table}_tenant_rls"
            cursor.execute(f"DROP POLICY IF EXISTS {policy} ON {table};")
            cursor.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0007_saas_tenants_and_rls"),
        ("identity", "0014_rolepermissionchange_role_change_time_idx_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="staffprofile",
            name="tenant",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="staff_profiles",
                to="core.tenant",
            ),
        ),
        migrations.AddField(
            model_name="roleassignment",
            name="tenant",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="role_assignments",
                to="core.tenant",
            ),
        ),
        migrations.RunPython(backfill_identity_tenants, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="staffprofile",
            name="tenant",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="staff_profiles",
                to="core.tenant",
            ),
        ),
        migrations.AlterField(
            model_name="roleassignment",
            name="tenant",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="role_assignments",
                to="core.tenant",
            ),
        ),
        migrations.RunPython(apply_identity_rls, remove_identity_rls),
    ]
