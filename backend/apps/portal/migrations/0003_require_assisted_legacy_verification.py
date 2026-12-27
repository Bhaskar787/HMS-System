"""Require assisted verification for all pre-existing portal accounts.

This deliberately cannot restore old passwords on rollback.
"""
from django.contrib.auth.hashers import make_password
from django.db import migrations, models


def retire_legacy_credentials(apps, schema_editor):
    Account = apps.get_model("portal", "PatientAccount")
    User = apps.get_model("identity", "User")
    alias = schema_editor.connection.alias
    accounts = Account.objects.using(alias)
    # Never change the credentials of an accidentally linked staff or superuser.
    users = User.objects.using(alias).filter(patient_account__isnull=False,
        staff_profile__isnull=True, is_superuser=False)
    for user_id in users.values_list("pk", flat=True).iterator():
        User.objects.using(alias).filter(pk=user_id).update(
            password=make_password(None), session_version=models.F("session_version") + 1,
            credential_digest=None, credential_expires_at=None, credential_purpose="")
    accounts.update(is_verified=False, phone_verified_at=None)


class Migration(migrations.Migration):
    dependencies = [
        ("portal", "0002_otpabusebucket_otpchallenge_and_more"),
        ("identity", "0009_authentication_lifecycle"),
    ]
    operations = [migrations.RunPython(retire_legacy_credentials)]
