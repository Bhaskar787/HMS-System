from rest_framework.permissions import BasePermission

from .access import portal_facility, validate_portal_selection
from .models import PatientAccount


def account_for(request):
    """Resolve the verified, exclusive mobile owner in the configured facility."""
    facility = portal_facility()
    validate_portal_selection(request)
    user = request.user
    if not user or not user.is_authenticated or not user.is_active:
        return None
    if not hasattr(request, "_patient_account"):
        from .patient_otp import verified_account_for_phone
        account = PatientAccount.objects.filter(user=user, patient__registered_facility=facility).first()
        verified = verified_account_for_phone(account.phone) if account and account.phone else None
        request._patient_account = verified if verified and verified.pk == account.pk else None
    return request._patient_account


class IsPatientAccount(BasePermission):
    message = "Patient login required."

    def has_permission(self, request, view):
        return account_for(request) is not None


class PortalAppointmentsEnabled(BasePermission):
    def has_permission(self, request, view):
        validate_portal_selection(request)
        portal_facility("appointments")
        return True
