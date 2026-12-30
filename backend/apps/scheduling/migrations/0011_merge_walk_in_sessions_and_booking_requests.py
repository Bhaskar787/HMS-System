# Joins two parallel 0009 branches: walk-in session fields (AJ) and appointment session end + booking requests (Bhaskar).

from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("scheduling", "0009_doctorschedule_session_type"),
        ("scheduling", "0010_bookingrequest"),
    ]

    operations = []
