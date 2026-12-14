import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("auth", "0012_alter_user_first_name_max_length"),
        ("identity", "0006_role_permission_change_audit"),
    ]

    operations = [
        migrations.CreateModel(
            name="RolePermissionCustomization",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("customized_at", models.DateTimeField(auto_now=True)),
                ("customized_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="customized_role_permissions", to=settings.AUTH_USER_MODEL)),
                ("group", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="permission_customization", to="auth.group")),
            ],
        ),
    ]
