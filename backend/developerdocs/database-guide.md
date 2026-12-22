# Database guide

## Identity and relationships

PostgreSQL stores all HMS domain records. Patient primary keys are UUIDs. UHIDs
are separate human-facing identifiers allocated using a locked number series.
Staff users and patient portal users have distinct eligibility checks. A
practitioner profile belongs to a staff profile. Role assignments join users,
groups, facilities and optional departments with validity and revocation fields.

[Full model relationship inventory](reference/model-relationships.md) and
[generated relationship diagram](diagrams/model-relationships.mmd) include
actual foreign keys, nullable links and deletion behavior.

:::figure database

## Patient and scheduling records

A patient belongs to a registering facility and may have contacts, encrypted
identifiers with lookup hashes, addresses, relationships and consent records.
Restricted and merged records have special visibility rules. The presence of a
merge model does not establish a complete merge or unmerge workflow.

A weekly DoctorSchedule links a practitioner, department and facility. Generated
Slot rows link to that schedule. Appointments reference the patient, practitioner
and slot. BookingRequest binds an optional retry key to its actor, facility and
appointment. Active-state uniqueness constraints prevent competing bookings.
The appointment captures its session end for deadline calculations.

PatientAccount links one user to one patient. OTPChallenge stores a keyed code
digest and encrypted payload, not the code. OTPAbuseBucket tracks limits.
AssistedVerification records authorized in-person recovery. SyntheticPortalProvenance
marks only new local synthetic registrations. StaffEmailDelivery stores delivery
metadata, without message bodies or credentials. SecurityAuditEvent and
RolePermissionChange retain security history.

## Deletion and migrations

PROTECT relationships prevent deletion of referenced rows. CASCADE and SET_NULL
are used on specific dependent or optional links. Review the generated inventory
and model definitions before any change. Preserve historical records and use
authorized lifecycle operations. Application-level audit immutability does not
prevent a database administrator from altering storage.

Important migrations include patients 0004 for UUID primary keys, identity 0009
for authentication lifecycle and 0010 for staff email onboarding, scheduling
0009 for captured session deadlines and 0010 for booking idempotency, and portal
0004 for synthetic provenance. Portal 0003 irreversibly retires legacy
patient-only passwords and clears prior verification. Scheduling 0009 backfills
from available schedule data, which may not reflect past schedule edits.
Scheduling 0006 rejects unmapped legacy references. Inspect each migration and
rehearse upgrades on an authorized protected clone before deployment.

## Inspection

Run `python manage.py showmigrations` and `python manage.py migrate --plan`
against the intended environment. Use `python manage.py makemigrations --check
--dry-run` for drift detection. Back up and verify restore before applying
approved migrations. Do not use a development database for automated tests.
