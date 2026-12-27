"""Real database fixtures for scheduling security tests."""
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.auth.models import Group
from django.utils import timezone

from apps.identity.models import RoleAssignment
from apps.portal.models import PatientAccount
from apps.patients.models import PatientContact
from .scope import SchedulingScope, patient_scope


def activate_doctor(staff):
    if not staff.user_id:
        staff.user = get_user_model().objects.create_user(username=f"test-doctor-{staff.pk}")
        staff.save(update_fields=["user"])
    group, _ = Group.objects.get_or_create(name="Doctor")
    RoleAssignment.objects.get_or_create(user=staff.user, group=group, facility=staff.facility,
        department=None, defaults={"valid_from": timezone.localdate()})
    return staff


def admin_scope(facility_id):
    from apps.identity.models import StaffProfile
    from apps.identity.rbac import sync_rbac
    group = Group.objects.filter(name="Front office").first()
    if group is None:
        sync_rbac()
        group = Group.objects.get(name="Front office")
    user, _ = get_user_model().objects.get_or_create(username=f"test-scheduler-{facility_id}")
    StaffProfile.objects.get_or_create(user=user, defaults={
        "staff_code": f"SCHED-{facility_id}", "full_name": "Synthetic scheduler", "facility_id": facility_id})
    RoleAssignment.objects.get_or_create(user=user, group=group, facility_id=facility_id,
        department=None, defaults={"valid_from": timezone.localdate()})
    return SchedulingScope(facility_id, actor=user, permission="appointments.write")


def online_scope(patient):
    from apps.core.modules import set_module_enabled
    set_module_enabled(patient.registered_facility, "portal", True)
    account = PatientAccount.objects.filter(patient=patient).first()
    if not account:
        user = get_user_model().objects.create_user(username=f"test-patient-{patient.pk}")
        phone = f"98{PatientAccount.objects.count() + 1:08d}"
        account = PatientAccount.objects.create(user=user, patient=patient, phone=phone,
            is_verified=True, phone_verified_at=timezone.now(), consent_at=timezone.now())
    PatientContact.objects.get_or_create(patient=patient, kind=PatientContact.Kind.MOBILE,
        value_normalized=account.phone, defaults={"value": account.phone,
        "belongs_to": PatientContact.BelongsTo.SELF, "is_current": True, "is_verified": True})
    return patient_scope(account)


def clinical_scope(appointment):
    staff = appointment.practitioner.staff
    return SchedulingScope(appointment.slot.facility_id, practitioner_id=appointment.practitioner_id,
                           actor=staff.user, permission="emr.write")
