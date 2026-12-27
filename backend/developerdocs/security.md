# Authentication, authorization and security

Record retention, global diagnostics and lifecycle confirmation rules are
documented in [the lifecycle policy](record-lifecycle.md).

## Authentication

The API uses SimpleJWT 5.5.1 with the custom `AuditJWTAuthentication`. Current settings configure 15-minute access tokens, 1-day refresh tokens, refresh rotation and blacklisting of rotated tokens. Login is `/api/v1/auth/login/`; `/refresh/` rotates/refreshes; `/logout/` blacklists the submitted refresh token; `/me/` returns authenticated identity and access context. New staff exchange an eight-digit invitation code for short-lived setup authorization and set their own password. `must_change_password` gates normal application access when required.

Frontend tokens are held in tab-scoped `sessionStorage` by the current client. This is more transient than local storage, but still accessible to same-origin JavaScript; protect against XSS and consider an HttpOnly-cookie design only as a separately coordinated API/security change.

## RBAC and scope

Role assignments combine role, facility, optional department and effective dates. The backend resolves the facility from `X-Facility-Code` and checks active staff/assignments; department scope narrows eligible rows. A module must be enabled at the selected facility and the requested action must be granted. `write` implies `read`; `approve` implies `read`; neither introduces delete permission. Role permission changes are global across holders of that role and create before/after audit snapshots.

| Role examples | Current relevant grants (catalog defaults) | Notes |
|---|---|---|
| Front office | registration.write, appointments.write | Desk registration and booking; backend facility scope still applies |
| Doctor | registration.read, appointments.read, appointments.manage_own_setup, emr.write | Own setup requires an active Doctor assignment; consultation transitions require the doctor’s own practitioner profile |
| Nurse | registration.read, appointments.read, nursing.write | Further modules are catalog grants, not proof their workflows exist |
| Hospital administrator | admin.write, hr.write, registration.read, appointments.read | No blanket bypass of facility filters |
| IT administrator | admin.write | No clinical/financial grants by default |

The independent `appointments.manage_own_setup` grant allows an active Doctor to manage their own practitioner registration and weekly clinic hours. Removing it blocks self-setup immediately. Facility-wide setup remains governed by `admin.write` and the Admin module. Role edits apply to all holders of that role. Run `python manage.py sync_rbac` after deploying new catalog permissions. Customized roles retain their saved grants and can be updated in Roles & permissions.

The role matrix is seeded in `identity/rbac_catalog.py`; actual live grants can be customized and must be checked through the RBAC API/database. This table is a concise catalog summary, not an exhaustive live permission export.

## Patient privacy and scheduling

Patient endpoints enforce facility and permission checks in the backend. Merged records are excluded from normal search/detail. Restricted records are excluded from ordinary flows; source-level exact UHID handling and role policy must be maintained with regression tests. Patient identifiers are encrypted at rest and hashed for matching; response serializers avoid returning raw identifier values. Appointment querysets scope facility, patient registration facility, department and restricted/merged patient state. Consultation actions are limited to the authenticated doctor's own practitioner profile.

## Audit and Django Admin

Core `SecurityAuditEvent` and identity `RolePermissionChange` are append-only. Security event metadata should be allowlisted and must never contain passwords, tokens, patient names, UHIDs, raw search text or encrypted identifier values. Admin protections in current source restrict token display/blacklist deletion, RBAC mutation, patient modification, scheduling lifecycle edits and core config/audit records. Read-only admin access remains distinct from application RBAC; Django superuser is not a substitute for facility-scoped application authorization.

## Deployment safeguards and gaps

Use environment variables for secrets, keep `.env` out of version control, rotate leaked credentials and use distinct production keys. Configure allowed hosts, HTTPS, secure cookies if used, CORS origins and database credentials per environment. Django uses the `Asia/Kathmandu` timezone and local CORS origins on port 5173. The inspected local configuration has no separate worker/scheduler deployment. Run security tests on the production database engine; SQLite test behavior does not establish PostgreSQL lock/constraint correctness. See [known limitations](known-limitations.md).

## Phase B3A administration and delegation

Global role definitions apply across facilities. Only active system superusers may edit them or read global permission-change history. Changes are recorded in the append-only role history and security audit.

| Actor | Staff and role administration |
| --- | --- |
| System superuser | Manage privileged and ordinary roles in the selected facility and edit global role definitions. |
| Facility administrator | Manage ordinary staff and delegatable roles within the authorized facility. Cannot manage system superusers, privileged accounts, or their own account through administration endpoints. |
| Department administrator | Manage ordinary staff and delegatable roles within the granted department only. Cannot grant facility-wide access or manage accounts with authority outside that department. |
| Ordinary staff | View their own effective access and use their authorized modules. |

Hospital administrator and IT administrator roles are reserved for system superusers. A customized role is also reserved if it includes administrative permissions or grants beyond its predefined catalog. Delegation checks examine stored grants, including permissions in currently disabled modules, so enabling a module later cannot elevate a delegated role. Accounts with Django permissions are protected from ordinary administrators.

Facility module changes, department creation and facility security history require facility-wide authority. Department scope is derived from active assignments and the selected department. Staff account, role and clinical setup operations validate target scope. Doctor self-setup retains its separate permission and ownership checks.

Synchronization reconciles uncustomized roles to the current default matrix and leaves explicitly customized roles unchanged. Retired permission records are retained for review but are excluded from effective permissions and the editable catalog.

## Phase B3B authentication lifecycle

SimpleJWT access and refresh tokens carry an account audience and session version. Each authenticated API request and refresh checks the current version, active account relationship and audience. Staff and patient accounts cannot use each other's API context. Password changes, account status transitions, staff status changes, logout and authorized administrative revocation invalidate all sessions for that user. Refresh rotation and blacklisting remain enabled. Logout therefore signs out other sessions as well.

An account with `must_change_password` cannot access normal application
features. Invitation exchange issues a short-lived setup authorization without
a staff JWT. Password setup consumes the authorization and revokes previous
sessions. The current client requests a new staff session after setup and opens
the role-aware workspace. Authorized reset uses a one-hour email link.
Replacement credentials invalidate earlier ones. See
[staff onboarding](staff-onboarding-email.md) for policy and delivery details.

Deploy the authentication lifecycle and staff email migrations before starting
the updated API. Existing JWTs without required claims require sign-in again.
Direct SQL and bulk updates can bypass model hooks. Use authorized services
for account changes and session revocation. Configure shared throttling and
HTTPS before deployment.

## Phase B3C patient authentication

See [Patient portal mobile verification](patient-portal-otp.md) for OTP controls, explicit assisted-recovery permissions, migration consequences and SMS deployment requirements.

## B3N2 lifecycle authorization

Facility lifecycle requires an active system superuser. Department lifecycle
requires facility-wide admin.write. Staff lifecycle uses B3A delegation and
protects self, superusers, privileged, patient-linked and externally associated
accounts. The service checks current scope and dependencies again when applying
a single-use confirmation. Facility and departure actions additionally require
password reauthentication with throttling. See [record lifecycle](record-lifecycle.md).

## B3N4A lifecycle security

Portal status changes and portal-link withdrawal revoke sessions. OTP login
completion checks the current session generation and ownership. Consent history
is append-only apart from withdrawal timestamps. Lifecycle confirmations
expire after five minutes and are single-use. Reauthentication attempts are
throttled at the API. See record-lifecycle.md for the approved policy.

## Patient correction security

Patient correction mutations use explicit field allowlists, scoped permissions
and immutable encrypted history. Sensitive changes require a state-bound,
single-use confirmation and password reauthentication. Admin has no mutation
surface for correction history. Raw identifiers and contacts are excluded from
security audit metadata. Direct database access remains outside application
immutability controls.

## B3N4C merge authorization

Both requester and approver require current facility-wide explicit merge grants
and separate password reauthentication. Superuser status alone grants no merge
authority. Expiring single-use confirmations bind the review to current records
and dependencies. Source portal accounts and unresolved appointments block
merging. Audit events contain references and outcomes only. Encrypted request
reasons and immutable merge decisions remain available to authorized history
reviewers. Privileged direct SQL can bypass application-level immutability.


## B3N5 integration audit

See the [B3N5 integration audit](phase-b3n5-integration-audit.md) for observed scope, lifecycle, confirmation, dependency and frontend limitations. The audit is historical. See the subsequent B3N5B and B3N5C sections for approved corrections.

## B3N5A patient access and RBAC

Department-only grants do not authorize general patient access. Facility-wide grants and the operation-specific permissions remain required. See [Patient authorization](patient-authorization.md) for the implemented explicit grant workflow. No RBAC catalog or default grants changed.

## B3N5C patient access

General department access requires a live explicit grant plus operation-specific
RBAC. Independent approval, password reauthentication, expiring single-use
confirmations, row locks and audit events protect issuance and revocation.
Restricted and merged patients remain excluded. No automatic grant backfill.

## B3N8 system and hospital administration

A Django System Super Admin controls global system configuration and role
definitions. Django `is_staff` permits Django Admin entry, subject to model
permissions and HMS read-only restrictions. Neither flag creates an HMS staff
profile or a facility role assignment. Hospital operations require the active
StaffProfile, selected facility, enabled module and the relevant scoped
permissions. Role assignments are effective only while active, unrevoked and
within their validity dates.

The existing permission resolver synthesizes catalog permissions for active
superusers. Schedule lifecycle, merge and department grant approval also
require explicit scoped grants. Do not treat a superuser's `auth/me` permission
list as proof of those grants. Consent management uses the current permission
resolver, while assisted portal recovery requires an explicit facility-wide
`portal.recover_account` grant. No new global bypass is needed.

### Provisioning an existing system administrator

1. Obtain authorization for the person, facility and scope. Verify the existing
   user is active, the facility is active, and the user has no StaffProfile.
   Check staff code uniqueness and existing assignments. Preserve the user,
   password, email, Django flags and existing role definitions.
2. The standard staff invitation endpoint creates a new user. It cannot link an
   existing one, and Django Admin is read-only. Use a separately reviewed,
   authorized provisioning operation for the initial association.
3. In one transaction, lock the existing user and active facility, create the
   active StaffProfile linked to that user, and record the association using
   the shared security audit writer. Use the existing role-assignment service
   to create the approved facility-wide Hospital administrator assignment with
   no department. Roll back if any validation or audit fails.
4. Confirm the account is unchanged, the assignment is active and the audit
   events exist. Review effective and explicit grants separately. Sign out and
   back in to refresh the client context.

The local example is recorded in [B3N8 readiness](phase-b3n8-local-readiness.md).
It is a development example, and production provisioning needs its own
identity verification and change approval. Do not grant extra permissions
through a shared role to resolve a missing profile.


## B3N9 audit workspace

Global permission history requires an active system superuser and admin.read.
Facility security events require admin.read at facility scope. The selected
facility is resolved on the server before filters are applied. Audit records
remain immutable. Workspace event responses omit network addresses and raw
resource identifiers and use the existing action metadata allowlist. Details
are rendered from the authorized page, without an additional detail endpoint.
The legacy event endpoint retains its response shape and blanks resource IDs
outside the administrative type allowlist.
Successful audit reads do not create another audit event. Existing
authorization denial logging remains active for rejected requests.

## C1I3C queue lifecycle integration

Queue mutations revalidate active scoped authorization and patient privacy within the transaction. Queue Admin minimizes sensitive fields. See [C1I3C](phase-c1i3c-queue-lifecycle.md).

## C1I3D discovery and scope

Historical appointment filters, booking availability and walk-in discovery use separate authorized data sources. See [scope alignment](phase-c1i3d-scope-alignment.md) for permissions and endpoint details.

## C1I3D scope alignment

C1I3D separates system authority from operational grants. Facility-wide and department-specific permissions are evaluated per assignment, with active facility, department, account and module checks. No superuser clinical bypass is permitted.


## C1I3E queue dashboard

Queue dashboard aggregates require explicit queue.read scope and existing patient visibility checks. Responses omit patient identifiers and use private, no-store caching. See [C1I3E](phase-c1i3e-queue-dashboard-alignment.md).


## C1I4A public queue

Public queue links are bearer secrets. Redact codes from proxy access logs and use no-store responses and no-referrer policies. See [C1I4A](phase-c1i4a-public-queue-integration.md).


## C1I4B queue audit

Queue mutations and mandatory security events share transactions. See [C1I4B](phase-c1i4b-transactional-audit.md) for redaction, denial handling and limitations.


## Queue authorization

Queue operations require explicit scoped grants and an active staff profile. Public code access is read-only and throttled. See [C1I6 queue handover](phase-c1i6-queue-handover.md).
