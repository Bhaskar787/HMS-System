import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("auth", "0012_alter_user_first_name_max_length"),
        ("identity", "0005_roleassignment_revocation"),
    ]

    operations = [
        migrations.CreateModel(
            name="RolePermissionChange",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("scope", models.CharField(default="global", editable=False, max_length=20)),
                ("permissions_before", models.JSONField(default=list)),
                ("permissions_after", models.JSONField(default=list)),
                ("changed_at", models.DateTimeField(auto_now_add=True)),
                ("changed_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="role_permission_changes", to=settings.AUTH_USER_MODEL)),
                ("group", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="permission_changes", to="auth.group")),
            ],
            options={"ordering": ["-changed_at", "-pk"]},
        ),
    ]
