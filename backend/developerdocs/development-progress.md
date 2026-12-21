# Development progress record

This record separates source-confirmed implementation from verification evidence. Repository history is available through Git; the current checked-out branch at documentation inspection was `bhaskar`, with HEAD `d6a3e53` (merge from `gitlab/main`). The working tree already contained application modifications and untracked files before this documentation work. No phase status is inferred from a task prompt alone.

| Phase / area | Objective and implementation found | Key source areas | Status |
|---|---|---|---|
| Core and identity foundation | Facility/department context, custom user, staff profiles, practitioner profiles, roles, dated role assignments, module switches, security audit events | `backend/apps/core/`, `backend/apps/identity/` | Implemented; broader suite has recent verification evidence below |
| Patient identity, MPI and directory | UUID patient primary key, separate UHID, registration/search/detail, facility-scoped paginated directory filters, masked directory contact, encrypted identifiers and privacy filters | `backend/apps/patients/`; migration `0004_patient_uuid_primary_key.py`; `frontend/src/features/patients/` | Completed and verified for this task; no schema migration required |
| Scheduling and appointments | Real FKs, department/practitioner choices, weekly schedules, slot generation, free-slot query, booking and appointment transitions | `backend/apps/scheduling/`, `identity/clinical_setup_views.py` | Implemented; routes are mounted; tests exist |
| Frontend architecture and workflows | React feature folders, React Router 7, auth provider, route guards, shared API client, patient, administration and scheduling features | `frontend/src/app/`, `features/`, `shared/` | Implemented in current tree; this doc pass did not rerun frontend checks |
| B2B1 token Django Admin | Raw refresh token is excluded from display/edit; blacklist records are read-only and deletion restricted | `identity/admin.py`, `identity/tests_token_admin.py` | Implemented; 70 admin-focused tests in aggregate were recently reported passed; inspect testing guide for scope |
| B2B2 RBAC Django Admin | RBAC and group registrations constrained/read-only; role assignment lifecycle protected | `identity/admin.py`, `identity/tests_rbac_admin.py` | Implemented; same aggregate admin test evidence |
| B2B3 Patient Django Admin | Patient and sensitive related-record admin operations restricted; privacy and facility scope applied | `patients/admin.py`, `patients/tests_admin.py` | Implemented; same aggregate admin test evidence |
| B2B4 Scheduling Django Admin | Scheduling model admin is facility/department scoped and lifecycle writes restricted | `scheduling/admin.py`, `scheduling/tests_admin.py` | Implemented; same aggregate admin test evidence |
| B2B5 Core/Identity Django Admin | Core configuration and security audit records are read-only; user/admin scope and safe token policies included; `NumberSeriesAdmin` uses existing `admin.read` | `core/admin.py`, `core/admin_security.py`, `identity/admin.py`, tests | Implemented; same aggregate admin test evidence |
| Timestamp base model | Current worktree has `AuditedModel(TimeStampedModel)` with `created_at`/`updated_at` inherited | `core/models.py` | Implemented in working tree; migration/check/test status should be verified before treating as complete |
| Future HMS modules | Module catalog includes future clinical and operational areas; corresponding APIs/UI are not generally present | `core` module catalog, `identity/rbac_catalog.py` | Partially implemented as catalog/configuration only; do not treat as operational modules |

## Verification evidence available at documentation time

Recent project work recorded 302 tests across relevant core, identity, patients and scheduling suites passing in an isolated test database, and a separate aggregate of 70 Django Admin-focused tests passing. Django checks, migration dry-run, Python compilation and `git diff --check` were also reported clean in the immediately preceding admin-security work. These are historical run results, not reruns performed while authoring these documents. This documentation pass did not run the application or tests. Confirm current tree results using [testing guide](testing.md).

The previous Phase B2 validation hit an existing `test_hms_db already exists` prompt when Django attempted to create its test database. Do not answer “yes” unless that database is disposable and its owner has confirmed it; instead configure an isolated disposable test database.

## Patient Directory task verification (2026-12-17)

- Backend: 170 tests across `apps.patients.tests_directory`, `apps.patients.tests`, `apps.patients.tests_search` and `apps.scheduling.tests` passed using a newly named disposable PostgreSQL test database; Django removed that test database after the run.
- Frontend: 25 Node tests passed; `pnpm lint` passed; `pnpm build` passed (TypeScript and Vite).
- Django `check` passed. `makemigrations --check --dry-run` reported `No changes detected`; no migration was created.
- Python `compileall` and `git diff --check` passed.
- OpenAPI schema generation completed and the directory response is documented. The repository-wide generator still reports serializer inference errors for unrelated APIViews; the new directory operation has an explicit unique operation ID.
- Component-level browser tests are not present in the current frontend test setup; the new frontend API contract and route access behavior are covered by the existing Node test approach.

## Completion semantics

“Implemented” does not imply production deployment, scheduled job orchestration, or verification on every database backend. API/UI integrations are mapped in [frontend integration](frontend-integration.md). Future modules and source areas not independently verified are listed as pending in [known limitations](known-limitations.md).
