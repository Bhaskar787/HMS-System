from django.db import transaction
from django.utils import timezone
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

from .models import RoleAssignment, StaffProfile


@transaction.atomic
def mark_staff_left(staff: StaffProfile, left_on=None) -> StaffProfile:
    """Staff leave (report 7.2: leavers are disabled automatically). Closes the
    staff record, disables the login, ends every role assignment and revokes
    every refresh token so no session survives."""
    left_on = left_on or timezone.localdate()
    staff.status = StaffProfile.Status.LEFT
    staff.left_on = left_on
    staff.save()

    user = staff.user
    if user is not None:
        user.is_active = False
        user.save(update_fields=["is_active"])

        for assignment in RoleAssignment.objects.filter(user=user):
            if assignment.valid_to is None or assignment.valid_to > left_on:
                assignment.valid_to = max(left_on, assignment.valid_from)
                assignment.save()

        for token in OutstandingToken.objects.filter(user=user):
            BlacklistedToken.objects.get_or_create(token=token)
    return staff