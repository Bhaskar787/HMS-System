"""Read-only lookups other modules may call instead of reading queue tables."""

from .models import WalkInTicket


def dashboard_summary(request, day):
    """Aggregate only the records visible under the existing queue read scope."""
    from django.db.models import Count
    from apps.identity.access import facility_for_request, granted_permission_codes
    from apps.identity.selectors import active_role_assignments, practitioner_for_user
    from apps.patients.selectors import visible_patient_queryset
    from .authorization import queue_patients, queue_scope, scoped_departments

    scope = queue_scope(request, "queue.read")
    facility = facility_for_request(request)
    departments = scoped_departments(scope)
    patients = visible_patient_queryset(facility)
    if scope.department_id is not None:
        patients = queue_patients(scope, departments.get(pk=scope.department_id))
    tickets = WalkInTicket.objects.filter(
        facility=facility, department__in=departments, patient__in=patients, session_date=day,
    )
    # A doctor without desk-management authority sees their own queue.
    grants = granted_permission_codes(request.user, facility=facility,
        department=departments.filter(pk=scope.department_id).first() if scope.department_id else None,
        explicit_only=True)
    if (active_role_assignments(request.user).filter(facility=facility, group__name="Doctor").exists()
            and not {"queue.write", "admin.write"}.intersection(grants)):
        from .services import doctor_day_tickets
        practitioner = practitioner_for_user(request.user, facility)
        if practitioner:
            clinical_scope = queue_scope(request, "emr.write")
            tickets = doctor_day_tickets(practitioner.pk, facility, day, scope=clinical_scope)
        else:
            tickets = tickets.none()

    def zero():
        return {"total": 0, **{status: 0 for status in WalkInTicket.Status.values}}

    total, by_department, by_practitioner = zero(), {}, {}
    rows = tickets.order_by().values("department_id", "department__name", "practitioner_id",
        "practitioner__staff__full_name", "status").annotate(count=Count("pk"))
    for row in rows:
        count, status = row["count"], row["status"]
        total["total"] += count
        total[status] += count
        for target, key, name in ((by_department, "department_id", "department__name"),
                                  (by_practitioner, "practitioner_id", "practitioner__staff__full_name")):
            item = target.setdefault(row[key], {"id": row[key], "name": row[name], "counts": zero()})
            item["counts"]["total"] += count
            item["counts"][status] += count
    return {"date": day, "counts": total, "departments": sorted(by_department.values(), key=lambda r: r["name"]),
            "practitioners": sorted(by_practitioner.values(), key=lambda r: r["name"])}


def unresolved_tickets(**scope):
    """Unresolved tickets, including consultations, for lifecycle dependency checks."""
    return WalkInTicket.objects.filter(status__in=WalkInTicket.ACTIVE, **scope)


def unresolved_ticket_states(**scope):
    """Stable dependency state for signed lifecycle previews."""
    return list(unresolved_tickets(**scope).order_by("pk").values_list("pk", "status"))


def has_active_walk_in_ticket(patient_id, practitioner_id, day):
    """True if the patient holds a live walk-in ticket with this doctor on this day."""
    return WalkInTicket.objects.filter(
        patient_id=patient_id, practitioner_id=practitioner_id, session_date=day,
        status__in=WalkInTicket.ACTIVE,
    ).exists()


def walk_in_discovery(scope, facility, query=""):
    """Discover actual bookable walk-in sessions, independently of appointment slots."""
    from datetime import timedelta
    from django.utils import timezone
    from apps.scheduling.models import DoctorSchedule
    from .authorization import authorize_department, scoped_departments
    from .services import LOOKAHEAD_DAYS, next_walk_in_session

    today = timezone.localdate()
    departments = scoped_departments(scope)
    pairs = DoctorSchedule.objects.filter(
        facility=facility, department__in=departments, is_active=True,
        session_type=DoctorSchedule.SessionType.WALK_IN,
        valid_from__lte=today + timedelta(days=LOOKAHEAD_DAYS),
    ).order_by().values_list("practitioner_id", "department_id").distinct()
    result = []
    for practitioner_id, department_id in pairs:
        opening = next_walk_in_session(practitioner_id, facility.pk, department_id=department_id)
        if opening is None:
            continue
        schedule = opening.schedule
        authorize_department(scope, schedule.department)
        staff = schedule.practitioner.staff
        if query and query.casefold() not in f"{staff.full_name} {schedule.practitioner.specialty}".casefold():
            continue
        result.append({"id": practitioner_id, "name": staff.full_name, "designation": staff.designation,
            "specialty": schedule.practitioner.specialty, "department_id": department_id,
            "department_name": schedule.department.name, "department_code": schedule.department.code})
    result.sort(key=lambda r: (r["name"], r["department_name"]))
    deps = {}
    for row in result:
        dep = deps.setdefault(row["department_id"], {"id": row["department_id"], "code": row["department_code"],
            "name": row["department_name"], "practitioner_count": 0})
        dep["practitioner_count"] += 1
    return {"configured_department_count": departments.count(),
            "departments": sorted(deps.values(), key=lambda d: d["name"]), "practitioners": result}
