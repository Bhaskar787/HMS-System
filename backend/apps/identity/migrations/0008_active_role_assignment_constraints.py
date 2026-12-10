from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):
    dependencies = [
        ("identity", "0007_role_permission_customization"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="roleassignment",
            name="uniq_role_assignment_with_department",
        ),
        migrations.RemoveConstraint(
            model_name="roleassignment",
            name="uniq_role_assignment_facility_wide",
        ),
        migrations.AddConstraint(
            model_name="roleassignment",
            constraint=models.UniqueConstraint(
                fields=("user", "group", "facility", "department", "valid_from"),
                condition=Q(department__isnull=False, revoked_at__isnull=True),
                name="uniq_role_assignment_with_department",
            ),
        ),
        migrations.AddConstraint(
            model_name="roleassignment",
            constraint=models.UniqueConstraint(
                fields=("user", "group", "facility", "valid_from"),
                condition=Q(department__isnull=True, revoked_at__isnull=True),
                name="uniq_role_assignment_facility_wide",
            ),
        ),
    ]
