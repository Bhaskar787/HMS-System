# Authentication, authorization and security

## Authentication

The API uses SimpleJWT 5.5.1 with the custom `AuditJWTAuthentication`. Current settings configure 15-minute access tokens, 1-day refresh tokens, refresh rotation and blacklisting of rotated tokens. Login is `/api/v1/auth/login/`; `/refresh/` rotates/refreshes; `/logout/` blacklists the submitted refresh token; `/me/` returns authenticated identity and access context. New staff use time-limited setup links and set their own password. `must_change_password` gates normal application access when required.

Frontend tokens are held in tab-scoped `sessionStorage` by the current client. This is more transient than local storage, but still accessible to same-origin JavaScript; protect against XSS and consider an HttpOnly-cookie design only as a separately coordinated API/security change.

## RBAC and scope

Role assignments combine role, facility, optional department and effective dates. The backend resolves the facility from `X-Facility-Code` and checks active staff/assignments; department scope narrows eligible rows. A module must be enabled at the selected facility and the requested action must be granted. `write` implies `read`; `approve` implies `read`; neither introduces delete permission. Role permission changes are global across holders of that role and create before/after audit snapshots.

| Role examples | Current relevant grants (catalog defaults) | Notes |
|---|---|---|
| Front office | registration.write, appointments.write | Desk registration and booking; backend facility scope still applies |
| Doctor | registration.read, appointments.read, emr.write | Consultation transitions require own registered practitioner profile |
| Nurse | registration.read, appointments.read, nursing.write | Further modules are catalog grants, not proof their workflows exist |
| Hospital administrator | admin.write, hr.write, registration.read, appointments.read | No blanket bypass of facility filters |
| IT administrator | admin.write | No clinical/financial grants by default |

The role matrix is seeded in `identity/rbac_catalog.py`; actual live grants can be customized and must be checked through the RBAC API/database. This table is a concise catalog summary, not an exhaustive live permission export.

## Patient privacy and scheduling

Patient endpoints enforce facility and permission checks in the backend. Merged records are excluded from normal search/detail. Restricted records are excluded from ordinary flows; source-level exact UHID handling and role policy must be maintained with regression tests. Patient identifiers are encrypted at rest and hashed for matching; response serializers avoid returning raw identifier values. Appointment querysets scope facility, patient registration facility, department and restricted/merged patient state. Consultation actions are limited to the authenticated doctor's own practitioner profile.

## Audit and Django Admin

Core `SecurityAuditEvent` and identity `RolePermissionChange` are append-only. Security event metadata should be allowlisted and must never contain passwords, tokens, patient names, UHIDs, raw search text or encrypted identifier values. Admin protections in current source restrict token display/blacklist deletion, RBAC mutation, patient modification, scheduling lifecycle edits and core config/audit records. Read-only admin access remains distinct from application RBAC; Django superuser is not a substitute for facility-scoped application authorization.

## Deployment safeguards and gaps

Use environment variables for secrets, keep `.env` out of version control, rotate leaked credentials and use distinct production keys. Configure allowed hosts, HTTPS, secure cookies if used, CORS origins and database credentials per environment. Django uses the `Asia/Kathmandu` timezone and local CORS origins on port 5173. The inspected local configuration has no separate worker/scheduler deployment. Run security tests on the production database engine; SQLite test behavior does not establish PostgreSQL lock/constraint correctness. See [known limitations](known-limitations.md).
