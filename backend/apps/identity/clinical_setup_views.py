"""Admin workflow for turning Doctor-role staff into schedulable practitioners."""
from drf_spectacular.utils import extend_schema
from apps.core import schema_serializers as shapes

from datetime import date, timedelta

from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import BasePermission
from rest_framework.response import Response

from apps.core.audit import record_security_event
from apps.core.models import Department
from apps.core.modules import is_module_enabled
from apps.identity.delegation import management_scope
from apps.identity.access import department_for_request, department_scope_is_valid, facility_for_request, staff_profile_for, user_has_permission, user_has_scoped_permission
from apps.identity.models import PractitionerProfile, RoleAssignment, StaffProfile
from apps.scheduling import services as scheduling_services
from apps.scheduling.models import Appointment, DoctorSchedule, Slot
from apps.scheduling.selectors import available_slots


class PractitionerSetupSerializer(serializers.Serializer):
    staff_code = serializers.CharField(max_length=20, required=False, default="")
    council = serializers.ChoiceField(choices=PractitionerProfile.Council.choices)
    registration_no = serializers.CharField(max_length=50)
    specialty = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
    valid_until = serializers.DateField(required=False, allow_null=True, default=None)

    def validate_valid_until(self, value):
        if value is not None and value < timezone.localdate():
            raise serializers.ValidationError("The registration expiry date must be today or later.")
        return value


class ScheduleSetupSerializer(serializers.Serializer):
    staff_code = serializers.CharField(max_length=20, required=False, default="")
    department_code = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")
    weekday = serializers.IntegerField(min_value=0, max_value=6)
    start_time = serializers.TimeField()
    end_time = serializers.TimeField()
    slot_minutes = serializers.IntegerField(min_value=5, max_value=240, default=30)
    valid_from = serializers.DateField(required=False, default=timezone.localdate)
    valid_to = serializers.DateField(required=False, allow_null=True, default=None)
    session_type = serializers.ChoiceField(
        choices=DoctorSchedule.SessionType.choices, default=DoctorSchedule.SessionType.APPOINTMENT,
        help_text="appointment = timed slots; walk_in = token queue",
    )
    room = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")
    walk_in_cutoff_minutes = serializers.IntegerField(
        min_value=0, max_value=240, default=30,
        help_text="Walk-in only: stop new tickets this many minutes before the session ends",
    )

    def validate(self, attrs):
        if attrs["end_time"] <= attrs["start_time"]:
            raise serializers.ValidationError({"end_time": "End time must be after start time."})
        if attrs["valid_from"] < timezone.localdate():
            raise serializers.ValidationError({"valid_from": "Choose today or a future date."})
        if attrs["valid_to"] and attrs["valid_to"] < attrs["valid_from"]:
            raise serializers.ValidationError({"valid_to": "End date must be on or after the start date."})
        return attrs


def _facility(request):
    facility = facility_for_request(request)
    if facility is None:
        return None, Response({"detail": "Select an authorized facility."}, status=status.HTTP_403_FORBIDDEN)
    return facility, None


class ClinicalSetupAccess(BasePermission):
    """Admins manage facility doctors; doctors may set up only their own record."""

    message = "Doctor setup is available to facility administrators and active doctors for their own record."

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated or not user.is_active:
            return False
        facility = facility_for_request(request)
        if facility is None or not department_scope_is_valid(request):
            return False
        department = department_for_request(request)
        requested_scope = request.query_params.get("scope", "")
        if requested_scope not in ("", "self"):
            return False
        if requested_scope == "self":
            if self._can_manage_own_record(user, facility, department):
                request.clinical_setup_scope = "self"
                return True
            return False
        if is_module_enabled(facility, "admin") and user_has_permission(
            user, "admin.write", facility=facility, department=department
        ):
            request.clinical_management_scope = management_scope(request)
            request.clinical_setup_scope = "facility"
            return True
        if self._can_manage_own_record(user, facility, department):
            request.clinical_setup_scope = "self"
            return True
        return False

    @staticmethod
    def _can_manage_own_record(user, facility, department):
        staff = _own_doctor_staff(user, facility, department)
        return bool(staff and is_module_enabled(facility, "appointments")
            and _own_setup_departments(user, facility, department).exists())


def _own_setup_departments(user, facility, selected=None):
    departments = Department.objects.filter(facility=facility, is_active=True)
    if selected:
        departments = departments.filter(pk=selected.pk)
    return departments.filter(pk__in=[d.pk for d in departments
        if _own_doctor_staff(user, facility, d) and user_has_scoped_permission(
            user, "appointments.manage_own_setup", facility=facility, department=d)])


def _own_doctor_staff(user, facility, department):
    if not user.is_authenticated or not user.is_active:
        return None
    staff = staff_profile_for(user)
    if not staff or staff.facility_id != facility.pk or staff.status != StaffProfile.Status.ACTIVE:
        return None
    today = timezone.localdate()
    active_doctor = RoleAssignment.objects.filter(
        user=user, facility=facility, group__name="Doctor", revoked_at__isnull=True,
        valid_from__lte=today,
    ).filter(Q(valid_to__isnull=True) | Q(valid_to__gte=today))
    if department is not None:
        active_doctor = active_doctor.filter(Q(department__isnull=True) | Q(department=department))
    active_doctor = active_doctor.exists()
    return staff if active_doctor else None


class OwnClinicalSessionsAccess(BasePermission):
    message = "An active doctor assignment and appointment read access are required."

    def has_permission(self, request, view):
        facility = facility_for_request(request)
        if facility is None or not department_scope_is_valid(request):
            return False
        staff = _own_doctor_staff(request.user, facility, department_for_request(request))
        return bool(staff and user_has_permission(
            request.user, "appointments.read", facility=facility, department=department_for_request(request)
        ))


def _target_staff(request, facility, staff_code=""):
    if getattr(request, "clinical_setup_scope", "facility") == "self":
        staff = staff_profile_for(request.user)
        if staff is None or (staff_code and staff.staff_code != staff_code):
            raise serializers.ValidationError({"staff_code": "You can only set up your own staff record."})
        return _staff_with_doctor_role(facility, staff.staff_code)
    if not staff_code:
        raise serializers.ValidationError({"staff_code": "Select a Doctor-role staff member."})
    staff = _staff_with_doctor_role(facility, staff_code)
    scope = getattr(request, "clinical_management_scope", None)
    return staff


def _doctor_staff(facility):
    today = timezone.localdate()
    doctor_group = Group.objects.filter(name="Doctor").first()
    if doctor_group is None:
        return StaffProfile.objects.none()
    assignments = RoleAssignment.objects.filter(
        facility=facility,
        group=doctor_group,
        revoked_at__isnull=True,
        valid_from__lte=today,
        user__is_active=True,
        user__staff_profile__status=StaffProfile.Status.ACTIVE,
        user__staff_profile__facility=facility,
    ).filter(Q(valid_to__isnull=True) | Q(valid_to__gte=today))
    return StaffProfile.objects.filter(user__in=assignments.values("user_id"), facility=facility,
        status=StaffProfile.Status.ACTIVE, user__is_active=True).select_related("department", "user").distinct()


def _staff_with_doctor_role(facility, staff_code):
    staff = get_object_or_404(_doctor_staff(facility), staff_code=staff_code)
    return staff


def _practitioner_data(staff):
    profile = getattr(staff, "practitioner", None)
    schedules = DoctorSchedule.objects.filter(practitioner=profile, facility=staff.facility, is_active=True) if profile else DoctorSchedule.objects.none()
    future_slots = _bookable_slots(Slot.objects.filter(practitioner=profile, facility=staff.facility)).count() if profile else 0
    active_schedules = schedules.count()
    if profile is None:
        state = "registration_required"
    elif profile.valid_until and profile.valid_until < timezone.localdate():
        state = "registration_expired"
    elif not active_schedules:
        state = "schedule_required"
    elif future_slots or schedules.filter(session_type=DoctorSchedule.SessionType.WALK_IN).exists():
        state = "ready"                       # walk-in sessions use tokens, so they need no slots
    else:
        state = "slots_pending"
    return {
        "staff_code": staff.staff_code,
        "full_name": staff.full_name,
        "designation": staff.designation,
        "department_code": staff.department.code if staff.department else None,
        "department_name": staff.department.name if staff.department else None,
        "practitioner_id": profile.pk if profile else None,
        "specialty": profile.specialty if profile else "",
        "council": profile.council if profile else "",
        "registration_no": profile.registration_no if profile else "",
        "valid_until": profile.valid_until.isoformat() if profile and profile.valid_until else None,
        "active_schedule_count": active_schedules,
        "upcoming_slot_count": future_slots,
        "setup_state": state,
    }


@extend_schema(responses=shapes.CategoryOption(many=True))
@api_view(["GET"])
@permission_classes([ClinicalSetupAccess])
def clinical_departments(request):
    facility, error = _facility(request)
    if error:
        return error
    scope = getattr(request, "clinical_management_scope", None)
    selected = department_for_request(request)
    departments = Department.objects.filter(facility=facility, is_active=True).order_by("name")
    if selected:
        departments = departments.filter(pk=selected.pk)
    if scope and scope.department:
        departments = departments.filter(pk=scope.department.pk)
    if getattr(request, "clinical_setup_scope", "") == "self":
        departments = [d for d in departments if _own_doctor_staff(request.user, facility, d)
            and user_has_scoped_permission(request.user, "appointments.manage_own_setup", facility=facility, department=d)]
    return Response([{"id": d.pk, "code": d.code, "name": d.name} for d in departments])


def _bookable_slots(queryset):
    return queryset.filter(pk__in=available_slots().values("pk"))


def _schedule_data(schedule, request=None):
    from apps.scheduling.lifecycle_services import allowed_actions
    available = _bookable_slots(Slot.objects.filter(schedule=schedule)).order_by("start_at")
    next_slot = available.first()
    return {
        "id": schedule.pk,
        "staff_code": schedule.practitioner.staff.staff_code,
        "practitioner_name": schedule.practitioner.staff.full_name,
        "department_code": schedule.department.code,
        "department_name": schedule.department.name,
        "weekday": schedule.weekday,
        "weekday_name": schedule.get_weekday_display(),
        "start_time": schedule.start_time.strftime("%H:%M"),
        "end_time": schedule.end_time.strftime("%H:%M"),
        "slot_minutes": schedule.slot_minutes,
        "session_type": schedule.session_type,
        "room": schedule.room,
        "walk_in_cutoff_minutes": schedule.walk_in_cutoff_minutes if schedule.is_walk_in else None,
        "walk_in_capacity": schedule.walk_in_capacity if schedule.is_walk_in else None,
        "valid_from": schedule.valid_from.isoformat(),
        "valid_to": schedule.valid_to.isoformat() if schedule.valid_to else None,
        "is_active": schedule.is_active,
        "lifecycle_actions": allowed_actions(request, schedule, "schedule"),
        "upcoming_slot_count": available.count(),
        "next_slot_date": timezone.localtime(next_slot.start_at).date().isoformat() if next_slot else None,
        "next_slot_time": timezone.localtime(next_slot.start_at).strftime("%H:%M") if next_slot else None,
    }


@extend_schema(responses=shapes.ClinicalSchedule(many=True))
@api_view(["GET"])
@permission_classes([OwnClinicalSessionsAccess])
def my_clinical_sessions(request):
    """Read the signed-in doctor's sessions without granting setup access."""
    facility, error = _facility(request)
    if error:
        return error
    schedules = DoctorSchedule.objects.filter(
        facility=facility, practitioner__staff__user=request.user,
    ).select_related("department", "practitioner__staff").order_by("weekday", "start_time")
    return Response([_schedule_data(schedule, request) for schedule in schedules])


@extend_schema(methods=["GET"], responses=shapes.PractitionerReadiness(many=True))
@extend_schema(methods=["POST"], request=PractitionerSetupSerializer, responses={201: shapes.PractitionerReadiness})
@api_view(["GET", "POST"])
@permission_classes([ClinicalSetupAccess])
def clinical_practitioners(request):
    """List Doctor-role staff readiness, or add the clinical registration record."""
    facility, error = _facility(request)
    if error:
        return error
    if request.method == "GET":
        staff_rows = _doctor_staff(facility)
        scope = getattr(request, "clinical_management_scope", None)
        if scope and scope.department:
            from django.db.models import Exists, OuterRef
            grants = RoleAssignment.objects.filter(user_id=OuterRef("user_id"), facility=facility,
                group__name="Doctor", revoked_at__isnull=True, valid_from__lte=timezone.localdate()
            ).filter(Q(valid_to__isnull=True) | Q(valid_to__gte=timezone.localdate())
            ).filter(Q(department__isnull=True) | Q(department=scope.department))
            staff_rows = staff_rows.filter(Exists(grants))
        if getattr(request, "clinical_setup_scope", "facility") == "self":
            staff_rows = staff_rows.filter(user=request.user)
        return Response([_practitioner_data(staff) for staff in staff_rows.order_by("full_name")])

    payload = PractitionerSetupSerializer(data=request.data)
    payload.is_valid(raise_exception=True)
    data = payload.validated_data
    with transaction.atomic():
        staff = _target_staff(request, facility, data.get("staff_code", ""))
        if hasattr(staff, "practitioner"):
            return Response({"detail": "This staff member already has a practitioner profile."}, status=status.HTTP_409_CONFLICT)
        try:
            profile = PractitionerProfile.objects.create(staff=staff, **{key: value for key, value in data.items() if key != "staff_code"})
        except IntegrityError:
            return Response({"detail": "That professional council registration number is already in use."}, status=status.HTTP_409_CONFLICT)
        record_security_event(request=request, actor=request.user, facility=facility,
            action="clinical.practitioner.registered", result="success", resource_type="staff",
            resource_id=staff.staff_code, metadata={"council": profile.council})
    return Response(_practitioner_data(staff), status=status.HTTP_201_CREATED)


@extend_schema(methods=["GET"], responses=shapes.ClinicalSchedule(many=True))
@extend_schema(methods=["POST"], request=ScheduleSetupSerializer, responses={200: shapes.ClinicalScheduleSaved, 201: shapes.ClinicalScheduleSaved})
@api_view(["GET", "POST"])
@permission_classes([ClinicalSetupAccess])
def clinical_schedules(request):
    """List facility schedules, or save one and generate its next 30 days of slots."""
    facility, error = _facility(request)
    if error:
        return error
    if request.method == "GET":
        schedules = DoctorSchedule.objects.filter(facility=facility).select_related(
            "department", "practitioner__staff"
        ).order_by("practitioner__staff__full_name", "weekday", "start_time")
        scope = getattr(request, "clinical_management_scope", None)
        if scope and scope.department:
            schedules = schedules.filter(department=scope.department)
        if getattr(request, "clinical_setup_scope", "facility") == "self":
            schedules = schedules.filter(practitioner__staff__user=request.user,
                department__in=_own_setup_departments(request.user, facility, department_for_request(request)))
        return Response([_schedule_data(schedule, request) for schedule in schedules])

    payload = ScheduleSetupSerializer(data=request.data)
    payload.is_valid(raise_exception=True)
    data = payload.validated_data
    try:
        with transaction.atomic():
            staff = _target_staff(request, facility, data.get("staff_code", ""))
            profile = getattr(staff, "practitioner", None)
            if profile is None:
                raise serializers.ValidationError({"staff_code": "Add the practitioner registration details before creating a schedule."})
            # Serialize creation and generation with booking and other setup requests.
            PractitionerProfile.objects.select_for_update().get(pk=profile.pk)
            from .lifecycle_services import lock_active_scope
            lock_active_scope(facility)
            staff.refresh_from_db()
            if staff.status != StaffProfile.Status.ACTIVE or not staff.user_id or not staff.user.is_active:
                raise serializers.ValidationError({"staff_code": "An active practitioner is required."})
            if profile.valid_until and profile.valid_until < data["valid_from"]:
                raise serializers.ValidationError({"valid_from": "The practitioner registration expires before this schedule starts."})
            department = staff.department
            requested_code = data.pop("department_code")
            if requested_code:
                department = get_object_or_404(Department, facility=facility, code=requested_code, is_active=True)
            if department is None:
                raise serializers.ValidationError({"department_code": "Choose an active department for this practitioner."})
            lock_active_scope(facility, department)
            scope = getattr(request, "clinical_management_scope", None)
            if scope and not scope.contains_department(department):
                from rest_framework.exceptions import PermissionDenied
                raise PermissionDenied("Department is outside your authorized scope.")
            if getattr(request, "clinical_setup_scope", "") == "self" and not user_has_scoped_permission(
                request.user, "appointments.manage_own_setup", facility=facility, department=department
            ):
                from rest_framework.exceptions import PermissionDenied
                raise PermissionDenied("No setup authority for this department.")
            from apps.scheduling.lifecycle_services import _doctor_role
            if not _doctor_role(staff, facility, department):
                raise serializers.ValidationError({"department_code": "An active Doctor assignment is required for this department."})
            schedule, created = DoctorSchedule.objects.get_or_create(
                facility=facility, department=department, practitioner=profile,
                weekday=data["weekday"], start_time=data["start_time"], end_time=data["end_time"],
                slot_minutes=data["slot_minutes"], valid_from=data["valid_from"], valid_to=data["valid_to"],
                session_type=data["session_type"],
                defaults={
                    "is_active": True, "room": data["room"],
                    "walk_in_cutoff_minutes": data["walk_in_cutoff_minutes"],
                },
            )
            if not schedule.is_active:
                return Response({"detail": "Use the authorized lifecycle restoration workflow."},
                                status=status.HTTP_409_CONFLICT)
            if created:
                from apps.core.lifecycle import LifecycleConflict
                from django.db.models import Q
                previous = DoctorSchedule.objects.filter(
                    practitioner=profile, facility=facility, department=department, is_active=False,
                    weekday=schedule.weekday, start_time__lt=schedule.end_time,
                    end_time__gt=schedule.start_time,
                ).filter(Q(valid_to__isnull=True) | Q(valid_to__gte=schedule.valid_from))
                if schedule.valid_to:
                    previous = previous.filter(valid_from__lte=schedule.valid_to)
                if previous.exists():
                    raise LifecycleConflict("Restore the existing inactive session through its lifecycle workflow.")
            scheduling_services.validate_no_overlapping_schedules(
                schedule, schedule.valid_from, schedule.valid_to or date.max)
            generation_end = min(data["valid_to"] or (timezone.localdate() + timedelta(days=30)), timezone.localdate() + timedelta(days=30))
            slots_created = 0
            if data["valid_from"] <= generation_end:
                slots_created = scheduling_services.generate_slots(data["valid_from"], generation_end,
                    facility_id=facility.pk, department_id=department.pk,
                    practitioner_id=profile.pk, schedule_id=schedule.pk)
            record_security_event(request=request, actor=request.user, facility=facility,
                action="clinical.schedule.saved", result="success", resource_type="doctor_schedule",
                resource_id=schedule.pk, metadata={"staff_code": staff.staff_code, "slots_created": slots_created})
    except DjangoValidationError as exc:
        messages = exc.message_dict if hasattr(exc, "message_dict") else exc.messages
        raise serializers.ValidationError(messages) from exc
    response = _schedule_data(schedule)
    response["slots_created"] = slots_created
    response["already_existed"] = not created
    return Response(response, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


def _role_registration(request, staff_code, role, council, *, department_roles=False):
    """Manage professional registration through authorized staff administration."""
    from apps.identity.delegation import require_staff_management
    from rest_framework.exceptions import PermissionDenied

    scope = management_scope(request)
    if not is_module_enabled(scope.facility, "admin"):
        raise PermissionDenied("Administration is disabled.")
    staff = get_object_or_404(StaffProfile, facility=scope.facility, staff_code=staff_code,
                              status=StaffProfile.Status.ACTIVE)
    require_staff_management(request, scope, staff)
    from apps.identity.lifecycle_services import protected_staff
    if protected_staff(staff, scope.facility, request.user):
        raise PermissionDenied("This staff account cannot be managed here.")
    today = timezone.localdate()
    assignments = RoleAssignment.objects.filter(user_id=staff.user_id, facility=scope.facility,
        group__name=role, revoked_at__isnull=True,
        valid_from__lte=today).filter(Q(valid_to__isnull=True) | Q(valid_to__gte=today))
    if not department_roles:
        assignments = assignments.filter(department__isnull=True)
    elif scope.department:
        assignments = assignments.filter(Q(department__isnull=True) | Q(department=scope.department))
    assigned = assignments.exists()
    if not assigned:
        raise PermissionDenied(f"An active authorized {role} assignment is required.")
    if request.method == "GET":
        profile = PractitionerProfile.objects.filter(staff=staff).first()
        return Response({"council": profile.council if profile else council,
            "registration_no": profile.registration_no if profile else "",
            "specialty": profile.specialty if profile else "",
            "valid_until": profile.valid_until if profile else None})
    payload = PractitionerSetupSerializer(data=request.data)
    payload.is_valid(raise_exception=True)
    data = payload.validated_data
    if data["council"] != council:
        raise serializers.ValidationError({"council": f"{role} registration requires {council}."})
    try:
        with transaction.atomic():
            StaffProfile.objects.select_for_update().get(pk=staff.pk)
            existing = PractitionerProfile.objects.select_for_update().filter(staff=staff).first()
            if existing and existing.council != council:
                return Response({"detail": "This staff member already has a different professional council registration."}, status=409)
            profile, _ = PractitionerProfile.objects.update_or_create(staff=staff,
                defaults={key: data[key] for key in ("council", "registration_no", "specialty", "valid_until")})
            record_security_event(request=request, actor=request.user, facility=scope.facility,
                action=f"clinical.{role.lower()}.registration_saved", result="success", resource_type="staff",
                resource_id=staff.staff_code, metadata={"council": profile.council})
    except IntegrityError:
        return Response({"detail": "That professional council registration number is already in use."}, status=409)
    return Response({"council": profile.council, "registration_no": profile.registration_no,
                     "specialty": profile.specialty, "valid_until": profile.valid_until})


@api_view(["GET", "POST"])
def pathologist_registration(request, staff_code):
    return _role_registration(request, staff_code, "Pathologist", PractitionerProfile.Council.NMC)


@api_view(["GET", "POST"])
def nurse_registration(request, staff_code):
    return _role_registration(request, staff_code, "Nurse", PractitionerProfile.Council.NNC)


@api_view(["GET", "POST"])
def professional_role_registration(request, staff_code, profession):
    """Record the council associated with an active clinical role."""
    from rest_framework.exceptions import NotFound
    roles = {
        "nurses": ("Nurse", PractitionerProfile.Council.NNC),
        "pathologists": ("Pathologist", PractitionerProfile.Council.NMC),
        "lab-technologists": ("Lab technologist", PractitionerProfile.Council.NHPC),
        "pharmacists": ("Pharmacist", PractitionerProfile.Council.NPC),
        "radiologists": ("Radiologist", PractitionerProfile.Council.NMC),
        "doctors": ("Doctor", PractitionerProfile.Council.NMC),
    }
    if profession not in roles:
        raise NotFound("Unknown clinical role.")
    role, council = roles[profession]
    return _role_registration(request, staff_code, role, council, department_roles=True)
