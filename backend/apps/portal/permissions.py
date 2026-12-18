from rest_framework.permissions import BasePermission

from .models import PatientAccount


def account_for(request):
    """The logged-in patient's account, or None (staff and anonymous users have none)."""
    user = request.user
    if not user or not user.is_authenticated:
        return None
    if not hasattr(request, "_patient_account"):
        request._patient_account = (
            PatientAccount.objects.select_related("patient").filter(user=user, is_active=True).first()
        )
    return request._patient_account


class IsPatientAccount(BasePermission):
    """Only logged-in patients with an active portal account."""

    message = "Patient login required."

    def has_permission(self, request, view):
        return account_for(request) is not None