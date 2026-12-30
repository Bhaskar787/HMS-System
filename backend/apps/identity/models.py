from django.conf import settings
from django.contrib.auth.models import AbstractUser, Group
from django.db import models
from django.db.models import F, Q

from apps.core.models import AuditedModel, Department, Facility, ImmutableAuditQuerySet
from apps.core.errors import AppendOnlyError
from apps.core.tenant_context import TenantScopedManager, TenantScopedManagerMixin


class RoleAssignmentQuerySet(models.QuerySet):
    def delete(self):
        raise AppendOnlyError("Role assignments must be revoked and retained.")

    def update(self, **kwargs):
        raise AppendOnlyError("Change role assignments through the delegation service.")

    def bulk_update(self, objs, fields, batch_size=None):
        raise AppendOnlyError("Role assignments cannot be bulk updated.")

    def bulk_create(self, objs, *args, **kwargs):
        raise AppendOnlyError("Create role assignments individually.")


class User(AbstractUser):
    """Login account. Staff details live in StaffProfile, not here."""

    must_change_password = models.BooleanField(default=False)
    session_version = models.PositiveBigIntegerField(default=0)
    credential_digest = models.CharField(max_length=64, unique=True, null=True, blank=True, editable=False)
    credential_expires_at = models.DateTimeField(null=True, blank=True, editable=False)
    credential_purpose = models.CharField(max_length=10, blank=True, editable=False)
    credential_attempts = models.PositiveSmallIntegerField(default=0, editable=False)

    def save(self, *args, **kwargs):
        # Serialize security-sensitive changes with credential redemption.
        fields = kwargs.get("update_fields")
        if self._state.adding or (fields is not None and not {"password", "is_active"} & set(fields)):
            return super().save(*args, **kwargs)
        from django.db import transaction
        with transaction.atomic():
            previous = type(self).objects.select_for_update().filter(pk=self.pk).values(
                "password", "is_active", "session_version", "credential_digest", "credential_expires_at", "credential_purpose"
            ).first()
            if previous:
                changed = any(
                    (fields is None or field in fields) and getattr(self, field) != previous[field]
                    for field in ("password", "is_active")
                )
                self.session_version = previous["session_version"] + int(changed)
                if not changed:
                    for field in ("credential_digest", "credential_expires_at", "credential_purpose"):
                        setattr(self, field, previous[field])
                if changed:
                    self.credential_digest = None
                    self.credential_expires_at = None
                    self.credential_purpose = ""
                    self.credential_attempts = 0
                if fields is not None:
                    kwargs["update_fields"] = set(fields) | {
                        "session_version", "credential_digest", "credential_expires_at", "credential_purpose", "credential_attempts"
                    }
            return super().save(*args, **kwargs)


class TenantRoleAssignmentManager(TenantScopedManagerMixin, models.Manager.from_queryset(RoleAssignmentQuerySet)):
    pass


class StaffProfile(AuditedModel):
    """HR record of a staff member. A login is optional and linked later,
    so staff can exist before (or without) an account."""

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        SUSPENDED = "suspended", "Suspended"
        ON_LEAVE = "on_leave", "On leave"
        LEFT = "left", "Left"

    staff_code = models.CharField(max_length=20, unique=True)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="staff_profile",
    )
    full_name = models.CharField(max_length=200)
    tenant = models.ForeignKey("core.Tenant", on_delete=models.PROTECT, related_name="staff_profiles")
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

    objects = TenantScopedManager()
    unscoped = models.Manager()

    class Meta:
        ordering = ["staff_code"]
        constraints = [
            models.CheckConstraint(
                condition=Q(left_on__isnull=True) | Q(joined_on__isnull=True) | Q(left_on__gte=F("joined_on")),
                name="staff_left_after_joined",
            ),
        ]

    def save(self, *args, **kwargs):
        if self.tenant_id is None and self.facility_id:
            self.tenant_id = self.facility.tenant_id
        fields = kwargs.get("update_fields")
        if self._state.adding or (fields is not None and "status" not in fields):
            return super().save(*args, **kwargs)
        from django.db import transaction
        from .sessions import revoke_user_sessions
        with transaction.atomic():
            previous = type(self).objects.select_for_update().filter(pk=self.pk).values_list("status", flat=True).first()
            result = super().save(*args, **kwargs)
            if previous != self.status and self.user_id:
                revoke_user_sessions(self.user_id)
            return result

    def __str__(self):
        return f"{self.staff_code} {self.full_name}"


class PractitionerProfile(AuditedModel):
    """Clinical registration details for doctors, nurses, pharmacists, etc."""

    class Council(models.TextChoices):
        NMC = "NMC", "Nepal Medical Council"
        NNC = "NNC", "Nepal Nursing Council"
        NHPC = "NHPC", "Nepal Health Professional Council"
        NPC = "NPC", "Nepal Pharmacy Council"

    staff = models.OneToOneField(StaffProfile, on_delete=models.PROTECT, related_name="practitioner")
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

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="role_assignments")
    group = models.ForeignKey(Group, on_delete=models.PROTECT, related_name="+")
    tenant = models.ForeignKey("core.Tenant", on_delete=models.PROTECT, related_name="role_assignments")
    facility = models.ForeignKey(Facility, on_delete=models.PROTECT, related_name="+")
    department = models.ForeignKey(Department, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    valid_from = models.DateField()
    valid_to = models.DateField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="revoked_role_assignments",
    )
    objects = TenantRoleAssignmentManager()
    unscoped = RoleAssignmentQuerySet.as_manager()

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("Role assignments must be revoked and retained.")

    def save(self, *args, **kwargs):
        if self.tenant_id is None and self.facility_id:
            self.tenant_id = self.facility.tenant_id
        if not self._state.adding:
            old = type(self).objects.filter(pk=self.pk).values(
                "user_id", "group_id", "facility_id", "department_id", "valid_from",
                "revoked_at", "revoked_by_id",
            ).first()
            if old and any(getattr(self, key) != old[key] for key in (
                "user_id", "group_id", "facility_id", "department_id", "valid_from",
            )):
                raise AppendOnlyError("Create a new assignment to change its identity or scope.")
            if old and old["revoked_at"] and (
                self.revoked_at != old["revoked_at"] or self.revoked_by_id != old["revoked_by_id"]
            ):
                raise AppendOnlyError("Revoked assignments cannot be restored in place.")
        return super().save(*args, **kwargs)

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
    action = models.CharField(max_length=40)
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
        indexes = [
            models.Index(fields=["-changed_at", "-id"], name="role_change_time_idx"),
            models.Index(fields=["group", "-changed_at", "-id"], name="role_change_group_time_idx"),
        ]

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


class TenantRolePermission(models.Model):
    """SaaS tenant-specific permission grant override for a role."""

    tenant = models.ForeignKey("core.Tenant", on_delete=models.CASCADE, related_name="role_permissions")
    group = models.ForeignKey(Group, on_delete=models.CASCADE, related_name="tenant_module_permissions")
    permission = models.ForeignKey(
        ModulePermission, on_delete=models.CASCADE, related_name="tenant_role_grants"
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "group", "permission"], name="uniq_tenant_role_permission"
            ),
        ]

    def __str__(self):
        return f"{self.tenant.slug}/{self.group.name}: {self.permission.code}"


class TenantRolePermissionCustomization(models.Model):
    """Marks a (tenant, group) pair whose grant set overrides global defaults."""

    tenant = models.ForeignKey("core.Tenant", on_delete=models.CASCADE, related_name="role_customizations")
    group = models.ForeignKey(Group, on_delete=models.CASCADE, related_name="tenant_customizations")
    customized_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="tenant_role_customizations"
    )
    customized_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "group"], name="uniq_tenant_role_customization"
            ),
        ]


class StaffEmailDelivery(models.Model):
    """Delivery metadata only. Credentials and email bodies are never stored here."""
    import uuid
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="staff_email_deliveries")
    purpose = models.CharField(max_length=10)
    status = models.CharField(max_length=10, default="pending")
    created_at = models.DateTimeField(auto_now_add=True)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
