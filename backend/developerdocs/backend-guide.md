# Backend guide

## Apps and responsibilities

| Django app | Responsibility | Important source |
|---|---|---|
| `core` | Facility and department configuration, module catalog/flags, number series, request audit context and immutable security events | `apps/core/models.py`, `services.py`, `modules.py`, `audit.py`, `admin.py` |
| `identity` | User accounts, staff and practitioner profiles, authentication, facility resolution, RBAC, onboarding and clinical setup | `apps/identity/models.py`, `views.py`, `services.py`, `access.py`, `permissions.py`, `role_admin_views.py`, `clinical_setup_views.py` |
| `patients` | Patient MPI, UHID generation, registration, search, record detail/update and protected identifiers | `apps/patients/models.py`, `services.py`, `selectors.py`, `serializers.py`, `views.py`, `uhid.py` |
| `scheduling` | Weekly doctor schedules, generated slots, availability and appointment lifecycle | `apps/scheduling/models.py`, `services.py`, `serializers.py`, `views.py` |

There is no separate domain-service deployment. Cross-app references exist (for example, `Appointment` relates to `Patient`, `PractitionerProfile`, `Facility` and `Department`); preserve owner-module validation and service boundaries when extending behavior.

## Data flow by app

### Core

`Facility` owns `Department` and per-facility `FacilityModule` switches. `Module` is the product-area catalog. `NumberSeries` provides serialized counters for identity values. `SecurityAuditEvent` stores immutable, non-PHI audit metadata; `record_security_event()` is the common writer. `AuditedModel` adds actor and timestamp fields through audit context.

### Identity

`User` is the login identity. `StaffProfile` stores HR/facility/department identity and can exist without a login; a one-to-one optional link joins it to `User`. `PractitionerProfile` is a separate one-to-one clinical registration attached to a staff profile. A Doctor role grants access but does not itself create practitioner registration or a bookable schedule. `RoleAssignment` links a user and Django Group to a facility, optionally a department, within a date range; revocation is soft (`revoked_at`, `revoked_by`).

`RolePermission` maps a seeded role/group to `ModulePermission`; `RolePermissionChange` stores append-only global before/after snapshots. Permission edits affect all current and future holders of that role. The role catalog is in `identity/rbac_catalog.py`.

### Patients

Registration request -> serializer validation -> registration service transaction -> duplicate checks and UHID sequence -> patient and related records -> safe output serializer. Search uses selectors, facility scope and privacy rules; identifiers are encrypted, hash-indexed for comparison, and output avoids raw identifier values. Patient primary keys are UUIDs; UHID is the human-facing unique identifier.

### Scheduling

Clinical setup stores practitioner registration and recurring weekly sessions. `generate_slots` materializes individual `Slot` rows. Availability selects free slots for practitioner/date and the request's facility. Booking delegates to `scheduling.services`; the service locks the slot within a transaction, validates facility/patient/practitioner eligibility, and creates an appointment. Status transitions use explicit service functions and security audit events.

## API implementation pattern

Views translate HTTP into serializer/service calls. Serializers validate shape and field-level rules. Services own multi-row transactions and lifecycle rules. Selectors own read queries where separated. The ORM and database constraints are a second line of defense. Keep sensitive response shaping in serializers and do not return model `__dict__` data.

## Management commands

| Command | Purpose | Operational note |
|---|---|---|
| `python manage.py seed_initial` | Seed module/RBAC catalogs and optional development demo accounts when `HMS_DEMO_PASSWORD` is supplied | Never set demo credentials in production |
| `python manage.py seed_patients` | Development patient seed data | Inspect options/source before use; operates on configured DB |
| `python manage.py generate_slots --days 30` | Materialize bookable slots ahead | Schedule externally if recurring generation is needed |
| `python manage.py expire_holds` | Expire timed online booking holds | Schedule externally at the desired cadence |
| `python manage.py mark_no_shows` | Mark eligible missed appointments | Schedule externally; verify local policy first |

No worker or scheduler service is configured in Docker Compose. Commands are not automatic merely because they exist.

## Tests

Each app has test modules under `backend/apps/<app>/`. Admin security suites are separate `tests_admin.py` files; see [testing](testing.md) for safe invocation.
