from django.conf import settings
from django.contrib.auth.models import AbstractUser, Group
from django.db import models
from django.db.models import F, Q

from apps.core.models import AuditedModel, Department, Facility, ImmutableAuditQuerySet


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
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="revoked_role_assignments",
    )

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
                condition=Q(department__isnull=False, revoked_at__isnull=True),
                name="uniq_role_assignment_with_department",
            ),
            models.UniqueConstraint(
                fields=["user", "group", "facility", "valid_from"],
                condition=Q(department__isnull=True, revoked_at__isnull=True),
                name="uniq_role_assignment_facility_wide",
            ),
        ]

    def __str__(self):
        return f"{self.user} - {self.group} @ {self.facility.code}"


class ModulePermission(models.Model):
    """A single action on a module, e.g. laboratory.approve (report 7.3)."""

    code = models.CharField(max_length=80, unique=True)
    module = models.ForeignKey("core.Module", on_delete=models.CASCADE, related_name="permissions")
    action = models.CharField(max_length=20)
    name = models.CharField(max_length=120)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(fields=["module", "action"], name="uniq_module_action"),
        ]

    def __str__(self):
        return self.code


class RolePermission(models.Model):
    """A default (or later customised) grant of a module permission to a role."""

    group = models.ForeignKey(Group, on_delete=models.CASCADE, related_name="module_permissions")
    permission = models.ForeignKey(ModulePermission, on_delete=models.CASCADE, related_name="role_grants")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["group", "permission"], name="uniq_role_permission"),
        ]

    def __str__(self):
        return f"{self.group.name}: {self.permission.code}"


class RolePermissionChange(models.Model):
    """Append-only audit snapshot for global role permission edits."""

    group = models.ForeignKey(Group, on_delete=models.PROTECT, related_name="permission_changes")
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="role_permission_changes"
    )
    scope = models.CharField(max_length=20, default="global", editable=False)
    permissions_before = models.JSONField(default=list)
    permissions_after = models.JSONField(default=list)
    changed_at = models.DateTimeField(auto_now_add=True)
    objects = ImmutableAuditQuerySet.as_manager()

    class Meta:
        ordering = ["-changed_at", "-pk"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("Role permission audit records are append-only.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Role permission audit records cannot be deleted.")


class RolePermissionCustomization(models.Model):
    """Marks a seeded role whose grant set is explicitly administrator-managed."""

    group = models.OneToOneField(Group, on_delete=models.CASCADE, related_name="permission_customization")
    customized_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="customized_role_permissions"
    )
    customized_at = models.DateTimeField(auto_now=True)
