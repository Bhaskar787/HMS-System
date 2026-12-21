# HMS Backend Architecture and API

This document preserves the original architecture/API entry point while correcting implementation drift. For the complete developer guide, start at [README](README.md).

## Current implementation

The backend is Django 5.2 + Django REST Framework with four apps (`core`, `identity`, `patients`, `scheduling`) and PostgreSQL. It is a modular monolith, not a collection of independently deployed services. The API is under `/api/v1/`; OpenAPI is at `/api/schema/` and Swagger UI at `/api/docs/`.

The scheduling app **is mounted** at `/api/v1/scheduling/` in `config/urls.py`. It exposes department/practitioner choices, free slots and appointment collection/actions. Patient primary keys are UUIDs and scheduling stores real foreign keys to patients, practitioner profiles, facilities and departments. Any older version of this report claiming scheduling is unmounted or that these links are opaque IDs is outdated.

## Backend boundaries

- `core`: facilities, departments, module flags, number series and security audit events.
- `identity`: users, staff/practitioner profiles, JWT, onboarding, facility access and RBAC.
- `patients`: UHID, patient registration/search/detail and protected identifiers.
- `scheduling`: schedules, slots, appointments and status-transition services.

See [backend guide](backend-guide.md), [architecture](architecture.md) and [database guide](database-guide.md) for model relationships and internal flow.

## Endpoint groups

| Group | Paths |
|---|---|
| Authentication | `/api/v1/auth/{login,refresh,logout,me}/`; `/api/v1/auth/password/{setup,change}/` |
| Facility/staff/clinical setup | `/api/v1/facilities/`, `/departments/create/`, `/staff/accounts/…`, `/clinical-setup/{practitioners,schedules}/` |
| Modules and RBAC | `/api/v1/modules/`, `/api/v1/rbac/{matrix,check}/`, `/staff/`, `/departments/`, `/roles/`, `/permissions/`, `/role-assignments/…`, `/role-permission-changes/`, `/security-events/` |
| Patients | `GET, POST /api/v1/patients/` (directory/register), `/registration-options/`, `/search/`, `/{patient_uuid}/` |
| Scheduling | `/api/v1/scheduling/departments/`, `/practitioners/`, `/slots/free/`, `/appointments/` and lifecycle actions |

Detailed method, access and payload descriptions are in [API reference](api-reference.md). Access checks combine authentication, permission, enabled module, facility scope and where applicable department/practitioner scope. See [security](security.md).

## Workflow and operations

Patient registration is transactional and creates a UHID; scheduling slot booking uses a service and database constraints to prevent conflicts. Scheduling maintenance commands exist (`generate_slots`, `expire_holds`, `mark_no_shows`) but Docker Compose does not run a recurring scheduler. See [workflows](workflows.md) and [backend guide](backend-guide.md).

## Configuration

Local configuration uses `backend/.env` from `.env.example`. PostgreSQL is configured by `DATABASE_URL`; do not place actual credentials in documentation. See [setup](setup.md).
