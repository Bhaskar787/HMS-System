# Hospital Management System Backend
## Architecture, API workflows, module connections, and patient identity

**Document type:** Engineering reference  
**Status:** Repository-aligned snapshot  
**Scope:** Backend and the current React client integration  
**Audience:** Backend/frontend engineers, technical reviewers, implementers, and maintainers  
**Last reviewed:** 15 December 2026

> This document distinguishes the architecture target described in the hospital architecture report from behavior present in this repository. It does not claim that unimplemented modules or unmounted routes are live.

## 1. Executive overview

The project is structured as a Django modular monolith with one PostgreSQL database. Installed domain apps currently include `core`, `identity`, `patients`, and `scheduling`. Each app groups its models, services, serializers, views, and migrations. The API is versioned under `/api/v1/`; Django REST Framework handles request parsing and permissions, and Simple JWT provides bearer-token authentication.

The intended request path is:

```text
Browser UI -> HTTP / JSON -> Django URL router -> view -> serializer -> service
                                                     |                     |
                                                     +-- auth / RBAC       +-> models / PostgreSQL
```

The architecture report says each module owns its tables. Cross-module database relationships such as an appointment referencing a patient are valid. The intended code boundary is that other modules use the owning module's services, selectors, or events instead of importing its models directly.

## 2. Scope and implementation status

The architecture report describes a broader hospital platform than the current backend. The installed Django apps in `backend/config/settings.py` are `core`, `identity`, `patients`, and `scheduling`. There are no current backend apps for EMR, admissions, laboratory, radiology, pharmacy, inventory, billing, insurance, or reporting in this repository snapshot.

| Capability | Current repository status |
|---|---|
| Health endpoint | Configured at `GET /api/v1/health/` |
| JWT login, refresh, logout, current-user profile | Configured under `/api/v1/auth/` |
| Module flags and role/permission administration | Routes configured in `config/urls.py`; permission-gated |
| Patient registration | Configured at `POST /api/v1/patients/` |
| Scheduling and appointment API | App routes exist in `apps/scheduling/urls.py`, but are not included in `config/urls.py`; not currently reachable at `/api/v1/` |
| OpenAPI schema and Swagger UI | Configured at `/api/schema/` and `/api/docs/` |
| Browser UI | Current React screen covers sign-in, module/access administration, and patient registration; not all report modules |

## 3. Modular monolith: how it works here

### 3.1 Runtime shape

The modules are Python packages in one Django project and run in one application process/deployment. They share a configured database and can use database transactions for workflows that cross modules. This is the defining operational advantage over splitting every feature into separately deployed services.

### 3.2 Data ownership and cross-module foreign keys

Each domain owns its model/table definitions. A foreign key can point across modules: for example, `Appointment.patient` points to `patients.Patient`. That is a database-level reference and preserves referential integrity. It does not grant another module permission to change patient-owned data.

The report's stricter access convention is:

1. The owning module defines and changes its models.
2. Other modules call the owner's service for commands, selector for queries, or subscribe to events.
3. Other modules do not import the owner's model as a general data-access interface.

This repository follows that convention in some places (for example, identity uses selectors for staff and active role assignments), but not consistently. `apps/scheduling/services.py` imports `Patient` and queries it directly in `book()`. That direct model access crosses the report's intended boundary even though the foreign key is legitimate. A patients selector/service could resolve and validate the patient for scheduling.

The report mentions automated import-linter contracts and code review as enforcement. No import-linter configuration was found in the repository file inventory reviewed for this document, so the boundary appears to rely on convention/review today.

### 3.3 Current module connection map

```mermaid
flowchart LR
  UI[React UI] --> API[Django REST API]
  API --> ID[identity: users, roles, permissions]
  API --> PAT[patients: MPI, UHID, contacts, identifiers]
  API --> SCH[scheduling: schedules, slots, appointments]
  API --> CORE[core: facility, department, numbering, audit]
  ID --> CORE
  PAT --> CORE
  SCH --> CORE
  SCH -. Appointment.patient FK .-> PAT
  SCH -. practitioner FK .-> ID
  SCH -. facility / department FK .-> CORE
```

`core` acts as a shared kernel for common records and infrastructure. `identity`, `patients`, and `scheduling` own their domain tables. The diagram shows both code-level calls and database references; those are related but not the same thing.

## 4. Primary keys, foreign keys, and patient identity

### 4.1 PK and FK roles

A primary key uniquely identifies one row. A foreign key stores a reference to a key in another table. In Django, a `ForeignKey` named `patient` normally exposes `patient_id` in SQL and references the target model's primary key.

In this project, `Patient.id` is a UUID primary key. `Patient.uhid` is a separate unique business identifier. It is intended to be readable and used with people; the UUID is the stable internal relational key. Do not substitute the UHID for the PK in foreign keys.

### 4.2 Main relationships in current models

```text
Facility (core)
  └── Patient.registered_facility_id -> Facility PK
  └── StaffProfile.facility_id       -> Facility PK
  └── DoctorSchedule.facility_id     -> Facility PK

Patient (patients, UUID PK; unique UHID)
  └── Appointment.patient_id         -> Patient.id
  ├── PatientContact.patient_id      -> Patient.id
  ├── PatientIdentifier.patient_id   -> Patient.id
  └── PatientAddress.patient_id     -> Patient.id

StaffProfile (identity)
  └── PractitionerProfile.staff_id   -> StaffProfile PK (one-to-one)
       └── DoctorSchedule.practitioner_id -> PractitionerProfile PK
       └── Slot.practitioner_id           -> PractitionerProfile PK
       └── Appointment.practitioner_id    -> PractitionerProfile PK

DoctorSchedule (scheduling)
  └── Slot.schedule_id               -> DoctorSchedule PK
       └── Appointment.slot_id       -> Slot PK
```

The scheduling models also store facility, department, and practitioner references on `Slot`, alongside `schedule_id`. Their `clean()`/save and service validation compare copied scope against the schedule. This is deliberate query-friendly duplication with consistency checks; direct SQL writes can bypass model validation, so database constraints or controlled write paths should be considered where stronger guarantees are needed.

### 4.3 Referential deletion behavior

Django's `on_delete` settings express deletion behavior. Examples in this code: scheduling references use `PROTECT` so booked clinical scheduling data is not casually removed; patient-owned contacts use `CASCADE`; nullable relationship references may use `SET_NULL`. These choices preserve or remove dependent rows according to domain intent.

## 5. UHID generation and registration workflow

The patient registration service generates an identifier in the format:

```text
<group prefix>-<7 digit sequence>-<Verhoeff check digit>
Example: A01-0012345-6
```

The prefix is the facility group's code, so branches in the same group share a numbering namespace. The check digit detects common single-digit and adjacent-digit transcription errors. It is an error-detection mechanism, not a security credential.

Registration flow in the current backend:

1. `POST /api/v1/patients/` reaches `register_patient`.
2. Authentication, `registration` module enablement, and `registration.write` permission are checked.
3. The facility is resolved from request context (the UI sends `X-Facility-Code`).
4. The serializer validates patient and nested contact/address/identifier/consent input.
5. In an atomic transaction, the service locks facilities in the group, checks likely duplicates, obtains the next UHID sequence under a row lock, creates the patient and related records, and commits together.
6. Active identity-document values are encrypted; lookup uses a keyed hash, while output exposes only last four characters.
7. A security event is recorded. The API returns `201 Created` with the patient UUID, UHID, and registration details.
8. Duplicate patient/identifier conflict returns `409 Conflict`; validation conflicts are returned as API errors.

The transaction means failure rolls back the patient, nested records, and counter together. The report's business intent of one patient identity across branches is reflected in the group-scoped UHID and duplicate check. The application still needs careful operational data stewardship and duplicate review.

## 6. API architecture and request lifecycle

### 6.1 Common request processing

1. The browser calls a configured API URL with JSON.
2. For authenticated calls, the frontend adds `Authorization: Bearer <access>` and `X-Facility-Code`.
3. Django resolves the route in `config/urls.py`.
4. JWT authentication identifies the user. Permissions can require an active user, facility module, role permission, and valid facility/department scope.
5. The serializer parses and validates input.
6. The view delegates business operations to services where implemented.
7. The ORM writes to PostgreSQL; foreign keys and unique/check constraints provide a final integrity layer.
8. The view returns JSON and an HTTP status. Error handling normalizes API exceptions; authorization failures can be audited.

### 6.2 Configured API routes

| Method | Route | Purpose |
|---|---|---|
| GET | `/api/v1/health/` | Health check |
| POST | `/api/v1/auth/login/` | Credentials to access/refresh JWTs; throttled |
| POST | `/api/v1/auth/refresh/` | Rotate/refresh access token |
| POST | `/api/v1/auth/logout/` | Blacklist refresh token |
| GET | `/api/v1/auth/me/` | Current user, staff, active roles, effective permissions, module flags |
| GET | `/api/v1/modules/` | List module flags for selected facility |
| PATCH | `/api/v1/modules/{code}/` | Toggle a facility module, subject to admin authorization |
| GET | `/api/v1/rbac/matrix/` | Role/permission matrix |
| GET | `/api/v1/rbac/check/` | Check permission according to view implementation |
| GET | `/api/v1/staff/` | Staff choices for administration |
| GET | `/api/v1/departments/` | Department choices |
| GET/POST | `/api/v1/role-assignments/` and `/create/` | List/create role assignments |
| DELETE | `/api/v1/role-assignments/{id}/` | Revoke role assignment |
| GET | `/api/v1/roles/`, `/api/v1/permissions/` | Role names and permission codes |
| PUT | `/api/v1/roles/{role_name}/permissions/` | Update role permission set |
| GET | `/api/v1/role-permission-changes/` | Permission-change audit history |
| GET | `/api/v1/security-events/` | Security event listing |
| POST | `/api/v1/patients/` | Register patient |
| GET | `/api/schema/` | OpenAPI schema |
| GET | `/api/docs/` | Swagger UI |

**Scheduling route status:** `apps/scheduling/urls.py` declares `GET .../slots/free/` and an appointment router, but `config/urls.py` does not currently `include()` that URL module. Therefore no scheduling route is mounted by the root URL configuration. Once mounted, its local paths still need a versioned include prefix (for example `/api/v1/`) to match the project's API convention.

### 6.3 Scheduling workflow implemented in services

Even though its API URLs are not mounted, the scheduling service code defines these business workflows:

1. Doctor schedules define facility, department, practitioner, weekday, session times, duration, and validity window.
2. Slot generation builds time slots in the configured Kathmandu timezone, checks schedule overlaps and scope, and reuses exact existing slots.
3. Free-slot query filters open slots by practitioner/date.
4. Booking locks the slot row, rejects blocked/past slots and inconsistent scope, resolves the patient, expires stale holds, and checks active-booking uniqueness.
5. Counter bookings become `booked`; online bookings become `held` for 10 minutes pending payment confirmation.
6. Confirmation changes a valid hold to booked; expiration, cancellation, check-in, and completion enforce status transitions.

Database uniqueness constraints guard one active appointment per slot and one active patient/practitioner appointment per date. Row locks and constraints address concurrent booking attempts.

## 7. Frontend UI and API interaction

The current React UI is a compact operational/admin screen, not the full hospital application described in the architecture report. It contains sign-in, module controls, role/permission matrix, staff/access administration, and a patient registration form.

### 7.1 Sign-in and session

1. User selects/enters facility code and enters username/password.
2. UI stores facility code and calls `/api/v1/auth/login/`.
3. Access and refresh tokens are held in browser `sessionStorage`.
4. UI calls `/api/v1/auth/me/`, then uses permissions and module flags to decide which sections to show.
5. API helper sends the bearer token and facility header on subsequent calls.
6. On `401`, it attempts one refresh and retries the original request once. If refresh fails, tokens are cleared.
7. Logout calls the backend logout endpoint and clears session state.

### 7.2 Authorization vs UI visibility

The frontend hides or disables actions based on the profile's effective permissions and enabled modules. This is a usability feature only. The API must enforce permissions independently on every protected endpoint; client-side visibility is not a security boundary.

### 7.3 Patient registration UI

The current form sends name, sex, date of birth, optional contact/address, and optional consent to `POST /api/v1/patients/`. On success it displays the returned UHID and clears fields. It does not currently present the full set of API-supported patient fields (for example, identifiers, family links, full address hierarchy, or category).

## 8. Security, access scope, and audit

- API defaults require authenticated users; login is the explicit unauthenticated path.
- Login has user and IP throttling.
- Access JWT lifetime is 15 minutes; refresh token lifetime is one day with rotation and blacklist support in settings.
- Authorization combines user status, role assignments, module enablement, permissions, and facility/department scope.
- The frontend sends facility context in `X-Facility-Code`; backend access helpers validate it against the user's staff/role scope.
- Patient registration records security events and returns safe conflict messages rather than raw database details.
- Identity-document fields use encryption and keyed hashes; secrets are supplied through environment settings.
- CORS currently allows the local Vite development origins shown in settings. Production origins need environment-appropriate configuration.

## 9. Data consistency and transaction boundaries

Use database constraints for facts that must always hold: uniqueness, required references, valid state shapes, and simple comparisons. Use transaction boundaries for multi-row workflows such as registration and booking. Use row locks where concurrent requests could allocate the same number or slot.

Application `clean()`/serializer checks improve feedback but are not a substitute for database constraints when integrity must survive every writer. Bulk operations and direct SQL can bypass model `save()` validation. Cross-module service boundaries should remain explicit even when modules share one transaction/database.

## 10. Operational API discovery

The project exposes OpenAPI schema at `/api/schema/` and Swagger UI at `/api/docs/`. Use these as the live API contract for mounted routes. After mounting scheduling, confirm its routes appear in the generated schema and are covered by authorization and request/response schemas.

For a running deployment, confirm migrations are applied, secrets are provisioned, the database is PostgreSQL as intended, allowed hosts/CORS are configured, and facility module flags are initialized. This document does not inspect a live deployment or database.

## 11. Recommended alignment actions

1. Mount `apps.scheduling.urls` in `config/urls.py` under `/api/v1/` so the scheduling API is reachable.
2. Replace the direct `Patient` model query in scheduling service with a patients-owned selector/service that returns a validated patient reference or an explicit not-found result.
3. Add/enforce import-linter contracts matching the report's rule that modules may depend on other modules' services/selectors/events, not models.
4. Decide whether scheduling's copied scope columns need stronger database-level protection for non-Django writers.
5. Keep future report claims labeled as planned until corresponding apps, routes, schemas, and workflows exist.

## 12. Source map

Primary implementation files reviewed:

- `backend/config/settings.py` - installed apps, authentication, database, timezone, CORS, API schema settings.
- `backend/config/urls.py` - currently mounted URLs.
- `backend/apps/core/models.py`, `modules.py`, `services.py` - shared masters, module flags, numbering.
- `backend/apps/identity/models.py`, `views.py`, `permissions.py`, `access.py`, `selectors.py` - identity and access control.
- `backend/apps/patients/models.py`, `views.py`, `services.py`, `uhid.py`, `serializers.py` - patient MPI and registration.
- `backend/apps/scheduling/models.py`, `urls.py`, `views.py`, `services.py`, `serializers.py` - appointment domain and unmounted route module.
- `frontend/src/api.ts`, `frontend/src/App.tsx` - browser API helper and current UI workflow.
- `Hospital_Management_System_Architecture_Report.pdf` - target architecture and functional intent; see especially report pages 11, 15, and the patient/scheduling sections.

---

**Maintenance note:** Update this document when URL wiring, app ownership, API contracts, or authentication behavior changes. The generated PDF is a reading copy of this Markdown source; update both together.
