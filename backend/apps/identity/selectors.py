from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

from .models import PractitionerProfile, RoleAssignment, StaffProfile


def active_role_assignments(user):
    """Role assignments valid today for this user."""
    today = timezone.localdate()
    return (
        RoleAssignment.objects.filter(user=user, valid_from__lte=today)
        .filter(Q(valid_to__isnull=True) | Q(valid_to__gte=today))
        .select_related("group", "facility", "department")
        .order_by("group__name", "facility__code")
    )


def staff_profile_for(user):
    return (
        StaffProfile.objects.filter(user=user)
        .select_related("facility", "department")
        .first()
    )


def registrations_expiring(within_days: int = 60):
    """Active practitioners whose council registration has expired or expires
    within the window (report 4.13: expiry reminders)."""
    limit = timezone.localdate() + timedelta(days=within_days)
    return (
        PractitionerProfile.objects.filter(
            staff__status=StaffProfile.Status.ACTIVE,
            valid_until__isnull=False,
            valid_until__lte=limit,
        )
        .select_related("staff")
        .order_by("valid_until")
    )