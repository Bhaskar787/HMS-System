from datetime import timedelta

from django.db.models import F, Q
from django.utils import timezone

from .models import PractitionerProfile, RoleAssignment, StaffProfile


def active_role_assignments(user):
    """Current grants only for active accounts, staff and facility records."""
    today = timezone.localdate()
    if not getattr(user, "is_authenticated", False) or not getattr(user, "is_active", False):
        return RoleAssignment.objects.none()
    return (
        RoleAssignment.objects.filter(
            user=user,
            user__staff_profile__status=StaffProfile.Status.ACTIVE,
            user__staff_profile__facility_id=F("facility_id"),
            facility__is_active=True,
            revoked_at__isnull=True,
            valid_from__lte=today,
        )
        .filter(Q(valid_to__isnull=True) | Q(valid_to__gte=today))
        .filter(
            Q(department__isnull=True)
            | Q(
                department__is_active=True,
                department__facility_id=F("facility_id"),
                department_id=F("user__staff_profile__department_id"),
            )
        )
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
    
def practitioner_for_user(user, facility):
    """The signed-in doctor's own practitioner profile at this facility, or None.
    Needs an active Doctor role there and a current council registration
    (used by the walk-in doctor's queue, so it never reads identity tables itself)."""
    if facility is None:
        return None
    if not active_role_assignments(user).filter(facility=facility, group__name="Doctor").exists():
        return None
    today = timezone.localdate()
    return (
        PractitionerProfile.objects.filter(
            staff__user=user, staff__facility=facility, staff__status=StaffProfile.Status.ACTIVE,
        )
        .filter(Q(valid_until__isnull=True) | Q(valid_until__gte=today))
        .select_related("staff")
        .first()
    )
