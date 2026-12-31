"""Fail-closed isolation and action-level scope for synthetic orders."""
import ipaddress
import os
import re
import socket
from dataclasses import dataclass

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection
from django.db.models import F, Q
from django.utils import timezone
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied

from apps.core.models import Department, Facility, FacilityModule
from apps.identity.access import facility_for_request
from apps.identity.models import PractitionerProfile, RoleAssignment, RolePermission, StaffProfile
from apps.identity.selectors import active_role_assignments
from apps.identity.sessions import validate_session
from apps.patients.models import Patient
from apps.patients.selectors import patients_in_department, visible_patient_queryset
from apps.portal.local_sms import LOOPBACK, local_request_allowed
from apps.scheduling.services import _share_lock

from .models import LabOrder
from .selectors import performing_departments

PLACE = "laboratory.order_place"
CLINICAL_READ = "laboratory.clinical_read"
REQUEST_CANCEL = "laboratory.order_cancel_request"
WORKLIST_READ = "laboratory.worklist_read"
DISPOSITION = "laboratory.order_disposition"
COLLECT = "laboratory.collect"
RESULT_ENTER = "laboratory.result_enter"
WORKLIST_ASSIGN = "laboratory.worklist_assign"
RESULT_VERIFY = "laboratory.result_verify"
RESULT_AUTHORIZE = "laboratory.result_authorize"
CRITICAL_NOTIFY = "laboratory.critical_notify"
CRITICAL_ACK = "laboratory.critical_ack"
REPORT_PREPARE = "laboratory.report_prepare"
REPORT_INTERNAL_READ = "laboratory.report_internal_read"
REPORT_ISSUE = "laboratory.report_issue"
REPORT_DISCLOSE = "laboratory.report_disclose"
REPORT_AMEND = "laboratory.report_amend"
REPORT_HISTORY = "laboratory.report_history"
REPORT_ACTIONS = {REPORT_PREPARE, REPORT_INTERNAL_READ, REPORT_ISSUE, REPORT_DISCLOSE, REPORT_AMEND, REPORT_HISTORY}
SPECIMEN_DISPOSITION = "laboratory.specimen_disposition"
ISOLATED_NAME = re.compile(r"(?:test_)?hms_otp_dev_[a-z0-9_]+")
CLINICAL_ACTIONS = {PLACE, CLINICAL_READ, REQUEST_CANCEL, CRITICAL_ACK}


def _loopback_database_peer(port):
    """Check the actual client TCP peer, including a local Docker port mapping."""
    try:
        fd = connection.connection.pgconn.socket
        with socket.socket(fileno=os.dup(fd)) as peer:
            address, peer_port, *_ = peer.getpeername()
            return ipaddress.ip_address(address).is_loopback and peer_port == int(port)
    except (AttributeError, OSError, TypeError, ValueError):
        return False


def require_synthetic_database(*, isolated_only=False):
    db = connection.settings_dict
    isolated = (settings.PORTAL_DEV_OTP_ISOLATED
                and not settings.PORTAL_DEV_OTP_ALLOW_HMS_DB
                and bool(ISOLATED_NAME.fullmatch(str(db.get("NAME", "")))))
    local_hms = (
        not isolated_only and settings.HMS_ENVIRONMENT == "development"
        and getattr(settings, "LABORATORY_DEVELOPMENT_HMS_DB_ENABLED", False)
        and settings.PORTAL_DEV_OTP_ALLOW_HMS_DB and not settings.PORTAL_DEV_OTP_ISOLATED
        and db.get("NAME") == "hms_db" and str(db.get("PORT")) == "5433"
        and bool(settings.ALLOWED_HOSTS) and set(settings.ALLOWED_HOSTS) <= LOOPBACK
    )
    if not (
        settings.HMS_ENVIRONMENT in {"development", "test"} and settings.DEBUG
        and settings.LABORATORY_SYNTHETIC_ORDERING_ENABLED
        and settings.LABORATORY_ORDER_INTEGRATION_MODE == "synthetic_disabled"
        and (isolated or local_hms)
        and db["ENGINE"] == "django.db.backends.postgresql" and db["HOST"] in LOOPBACK and db["PORT"]
        and not db.get("OPTIONS")
        and not any(os.environ.get(key) for key in ("PGHOSTADDR", "PGSERVICE"))
    ):
        raise PermissionDenied("Synthetic laboratory ordering is unavailable.")
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_database(), host(inet_server_addr()), inet_server_port()")
        name, address, port = cursor.fetchone()
    if name != db["NAME"] or not address or not port:
        raise PermissionDenied("Synthetic laboratory ordering is unavailable.")
    try:
        server_address = ipaddress.ip_address(address)
        direct = server_address.is_loopback and str(port) == str(db["PORT"])
        docker_local = (local_hms and server_address.is_private and not server_address.is_loopback
                        and port == 5432 and _loopback_database_peer(db["PORT"]))
    except ValueError:
        direct = docker_local = False
    if not (direct or docker_local):
        raise PermissionDenied("Synthetic laboratory ordering is unavailable.")



def require_synthetic_environment(request):
    if not local_request_allowed(request):
        raise PermissionDenied("Synthetic laboratory ordering is unavailable.")
    require_synthetic_database()


@dataclass(frozen=True)
class OrderScope:
    facility: Facility
    department: Department
    practitioner: PractitionerProfile | None
    facility_wide: bool
    collecting: bool = False

    def patients(self):
        rows = visible_patient_queryset(self.facility).filter(status=Patient.Status.ACTIVE)
        if not self.facility_wide:
            rows = patients_in_department(rows, facility=self.facility, department=self.department)
        return rows

    def orders(self):
        rows = LabOrder.objects.filter(
            facility=self.facility, patient__in=self.patients(),
            synthetic_provenance__account__patient_id=F("patient_id"),
            synthetic_provenance__account__is_active=True,
            synthetic_provenance__account__contact_reverification_required=False,
            synthetic_provenance__account__is_verified=False,
            synthetic_provenance__account__phone_verified_at__isnull=True,
            synthetic_provenance__account__user__is_active=True,
            requesting_department__is_active=True,
            performing_department__in=performing_departments(self.facility),
        )
        if self.collecting:
            return rows.filter(requesting_department=self.department)
        if self.practitioner:
            return rows.filter(requesting_department=self.department, ordering_practitioner=self.practitioner)
        return rows.filter(performing_department=self.department)


def _assignment_authority(user, facility, department, roles, permissions, *, lock):
    assignments = active_role_assignments(user).filter(facility=facility).filter(
        Q(department__isnull=True) | Q(department=department))
    if roles is not None:
        assignments = assignments.filter(group__name__in=roles)
    if lock:
        for key in assignments.order_by("pk").values_list("pk", flat=True):
            _share_lock(RoleAssignment, key)
    grants = RolePermission.objects.filter(group_id__in=assignments.values("group_id"),
                                           permission__code__in=permissions)
    if lock:
        for key in grants.order_by("pk").values_list("pk", flat=True):
            _share_lock(RolePermission, key)
    if set(grants.values_list("permission__code", flat=True)) != permissions:
        raise PermissionDenied("Explicit laboratory order authority is required.")
    wide = grants.filter(group_id__in=assignments.filter(department__isnull=True).values("group_id"))
    return set(wide.values_list("permission__code", flat=True)) == permissions


def authorize_order(request, permission, *, lock=False, bench=False):
    if not request.auth:
        raise AuthenticationFailed("A current staff session is required.")
    require_synthetic_environment(request)
    user = request.user
    facility = facility_for_request(request)
    code = request.headers.get("X-Department-Code")
    if (not facility or not code or request.query_params.get("department")
            or request.query_params.get("facility")):
        raise PermissionDenied("Select an authorized laboratory order facility and department.")
    clinical = permission in CLINICAL_ACTIONS
    collecting = permission == COLLECT
    assessing = permission == SPECIMEN_DISPOSITION or bench
    staff = StaffProfile.objects.filter(user=user, facility=facility).first()
    practitioner = PractitionerProfile.objects.filter(staff=staff).first() if staff and (clinical or collecting or assessing) else None
    if lock:
        if practitioner:
            _share_lock(PractitionerProfile, practitioner.pk)
            practitioner = PractitionerProfile.objects.filter(pk=practitioner.pk).first()
        _share_lock(Facility, facility.pk)
        facility = Facility.objects.filter(pk=facility.pk, is_active=True).first()
        if facility is None:
            raise PermissionDenied("The facility is unavailable.")

    flags = FacilityModule.objects.filter(facility=facility, module_id="laboratory")
    flag = (flags.select_for_update() if lock else flags).first()
    if not flag or not flag.is_enabled:
        raise PermissionDenied("The laboratory module is disabled.")
    departments = facility.departments if clinical or collecting else performing_departments(facility)
    department = departments.filter(code=code, is_active=True, is_clinical=True).first()
    if department and lock:
        _share_lock(Department, department.pk)
        department = departments.filter(pk=department.pk, is_active=True, is_clinical=True).first()
    if department is None:
        raise PermissionDenied("Select an eligible clinical or performing department.")

    if lock and staff:
        _share_lock(get_user_model(), user.pk)
        # Employment updates already lock staff before updating the user.
        # A nonblocking staff lock avoids a cycle with that writer.
        staff = StaffProfile.objects.select_for_update(nowait=True, no_key=True).filter(pk=staff.pk).first()
        user.refresh_from_db()
        validate_session(user, request.auth, "staff", request=request)
    if not staff or not user.is_active or staff.facility_id != facility.pk or staff.status != StaffProfile.Status.ACTIVE:
        raise PermissionDenied("Active facility staff is required.")
    disposition_roles = {
        PractitionerProfile.Council.NHPC: ("Lab technologist",),
        PractitionerProfile.Council.NMC: ("Pathologist",),
    }
    if clinical or collecting or assessing:
        councils = (disposition_roles if assessing else
                    {PractitionerProfile.Council.NNC if collecting else PractitionerProfile.Council.NMC})
        if (not practitioner or practitioner.staff_id != staff.pk or not practitioner.registration_no.strip()
                or practitioner.council not in councils
                or (practitioner.valid_until and practitioner.valid_until < timezone.localdate())):
            raise PermissionDenied("A current practitioner registration for this action is required.")
    if collecting:
        wide = _assignment_authority(user, facility, department, None, {COLLECT}, lock=lock)
    elif assessing:
        roles = disposition_roles[practitioner.council]
        if bench and ((permission in {RESULT_ENTER, RESULT_VERIFY} and roles != ("Lab technologist",))
                      or (permission in ({WORKLIST_ASSIGN, RESULT_AUTHORIZE} | REPORT_ACTIONS) and roles != ("Pathologist",))):
            raise PermissionDenied("The requested bench action requires the matching professional role.")
        permissions = {WORKLIST_READ, permission} if bench else {SPECIMEN_DISPOSITION}
        if permission in REPORT_ACTIONS:
            permissions = {permission}
        wide = _assignment_authority(user, facility, department, roles, permissions, lock=lock)
    else:
        roles = ("Doctor",) if clinical else ("Lab technologist", "Pathologist")
        read = CLINICAL_READ if clinical else WORKLIST_READ
        wide = _assignment_authority(user, facility, department, roles, {permission, read}, lock=lock)
    return OrderScope(facility, department, None if assessing else practitioner, wide, collecting=collecting)
