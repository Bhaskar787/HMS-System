from django.conf import settings
from django.contrib.auth.models import AbstractUser, Group
from django.db import models
from django.db.models import F, Q

from apps.core.models import AuditedModel, Department, Facility


class User(AbstractUser):
    """Login account. Staff details live in StaffProfile, not here."""

    must_change_password = models.BooleanField(default=False)


class StaffProfile(AuditedModel):
    """HR record of a staff member. A login is optional and linked later,
    so staff can exist before (or without) an account."""

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        ON_LEAVE = "on_leave", "On leave"
        LEFT = "left", "Left"

    staff_code = models.CharField(max_length=20, unique=True)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="staff_profile",
    )
    full_name = models.CharField(max_length=200)
    facility = models.ForeignKey(Facility, on_delete=models.PROTECT, related_name="staff")
    department = models.ForeignKey(
        Department, null=True, blank=True, on_delete=models.PROTECT, related_name="staff"
    )
    designation = models.CharField(max_length=100, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    joined_on = models.DateField(null=True, blank=True)
    left_on = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["staff_code"]
        constraints = [
            models.CheckConstraint(
                condition=Q(left_on__isnull=True) | Q(joined_on__isnull=True) | Q(left_on__gte=F("joined_on")),
                name="staff_left_after_joined",
            ),
        ]

    def __str__(self):
        return f"{self.staff_code} {self.full_name}"


class PractitionerProfile(AuditedModel):
    """Clinical registration details for doctors, nurses, pharmacists, etc."""

    class Council(models.TextChoices):
        NMC = "NMC", "Nepal Medical Council"
        NNC = "NNC", "Nepal Nursing Council"
        NHPC = "NHPC", "Nepal Health Professional Council"
        NPC = "NPC", "Nepal Pharmacy Council"

    staff = models.OneToOneField(StaffProfile, on_delete=models.CASCADE, related_name="practitioner")
    specialty = models.CharField(max_length=100, blank=True)
    council = models.CharField(max_length=5, choices=Council.choices)
    registration_no = models.CharField(max_length=50)
    valid_until = models.DateField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["council", "registration_no"], name="uniq_council_registration"),
        ]

    def __str__(self):
        return f"{self.staff.full_name} ({self.council} {self.registration_no})"


class RoleAssignment(AuditedModel):
    """A role (Django Group) held by a user at a facility, optionally
    narrowed to one department and a date range."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="role_assignments")
    group = models.ForeignKey(Group, on_delete=models.PROTECT, related_name="+")
    facility = models.ForeignKey(Facility, on_delete=models.PROTECT, related_name="+")
    department = models.ForeignKey(Department, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    valid_from = models.DateField()
    valid_to = models.DateField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(valid_to__isnull=True) | Q(valid_to__gte=F("valid_from")),
                name="role_valid_to_after_from",
            ),
            # No duplicate assignment. Two constraints because a NULL
            # department never compares equal in a plain unique constraint.
            models.UniqueConstraint(
                fields=["user", "group", "facility", "department", "valid_from"],
                condition=Q(department__isnull=False),
                name="uniq_role_assignment_with_department",
            ),
            models.UniqueConstraint(
                fields=["user", "group", "facility", "valid_from"],
                condition=Q(department__isnull=True),
                name="uniq_role_assignment_facility_wide",
            ),
        ]

    def __str__(self):
        return f"{self.user} - {self.group} @ {self.facility.code}"