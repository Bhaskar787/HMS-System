# Frontend and backend integration

## Structure

The React TypeScript client lives in frontend/src. app/ contains the router,
route paths, layout, workspace navigation and guards. features/ contains auth,
administration, patients, scheduling and portal screens and API adapters.
shared/api contains the HTTP client, session handling, pagination and booking
retry keys. Shared UI components supply consistent forms and controls.

## Staff and patient sessions

AuthProvider handles staff login, facility selection and profile loading.
Invitation exchange returns a short-lived setup authorization. The setup
screen submits a permanent password and requests a staff session, then opens
the permission-aware workspace. Reset links use a URL fragment removed from
the address bar. The setup authorization is held in page memory.

Portal authentication has a separate session client and verified patient
profile. OTP forms request and verify purpose-bound challenges. Staff and
patient tokens are kept separately in tab sessionStorage. Facility context
is stored separately for staff. Same-origin JavaScript can access these tokens,
so deploy with HTTPS, a restrictive content security policy and XSS controls.

The shared client retries eligible requests once after a single-flight refresh.
It does not retry permission denials, conflicts or throttling. Logout clears
the local session and requests server revocation. Failed revocation is surfaced.
Do not log bearer tokens, OTPs or recovery links.

## Routes and access

| Route | Purpose |
|---|---|
| /login | Staff and patient entry |
| /login/setup-password | Invitation and reset completion |
| /setup-password | Compatibility route for older links |
| / | Staff workspace |
| /administration/assignments | Staff management |
| /administration/rbac | Role matrix |
| /administration/access | Own effective access |
| /administration/modules | Facility module configuration |
| /administration/doctors | Facility practitioner setup |
| /my-clinical-setup | Authorized doctor self-setup |
| /my-clinic-sessions | Own sessions |
| /patients | Patient directory |
| /patients/register | Staff patient registration |
| /patients/:patientId | Patient profile |
| /appointments | Staff appointment list |
| /appointments/book | Staff booking workflow |
| /portal | Patient workspace |
| /portal/book | Patient booking |
| /portal/appointments | Patient appointment history |

Route guards reflect permissions and module flags returned by the backend.
Facility switching is restricted by backend policy. The backend validates
every protected action independently. A doctor without setup permission can
view own sessions when appointment read access permits it.

## Integration behavior

VITE_API_URL selects the trusted API origin. Vite defaults to the local 8001
API. Use a stable idempotency key when retrying the same booking intent.
Display validation, unavailable service, conflict and rate-limit errors in
the relevant form. Refresh available slots after a conflict. Browser storage
may be unavailable, in which case booking intent fallback is in memory.
Run pnpm test, pnpm lint and pnpm build from frontend.


## B3N5 integration audit

See the [B3N5 integration audit](phase-b3n5-integration-audit.md) for observed scope, lifecycle, confirmation, dependency and frontend limitations. Its recommendations await approval and do not change the current policy.

## B3N5B request scope

Use the shared `facilityApi` helper for explicitly facility-wide portal account
status and lifecycle preview/confirmation requests. It keeps the facility header
and omits the department header for that request. Ordinary `api` requests retain
the selected department. The server independently checks facility-wide grants;
omitting a header never grants access. Context changes still cancel pending
requests. Correction controls require registration write and the applicable
correction permissions.

## B3N6 lifecycle integration

The shared authorization scope resets workspace state and pending staff requests
when account, facility, department, roles, permissions or modules change. The
staff profile is revalidated on focus and every 60 seconds while visible.
Patient directory and profile views revalidate access and clear data on denial.
The shared confirmation dialog clears passwords on expiry or stale review and
requires a new preview. Backend authorization and expiry remain authoritative.
See [B3N6 acceptance](phase-b3n6-frontend-acceptance.md).


## B3N9 RBAC workspace

The sidebar opens /administration/rbac. Internal tabs link to
/administration/rbac/history and /administration/rbac/security-events.
History is available to system superusers with admin.read. Events require
facility-wide admin.read in the selected facility. The editor does not load
audit rows. The audit pages use debounced filters, cursor navigation and
Nepal time. Changing authorization scope remounts the table and discards
obsolete responses. Filter values and event payloads are kept in component
state. Facility selection uses the existing workspace control.

## Laboratory staff routes

The /laboratory routes use the Carepoint sidebar and operational department selector. The workspace exposes only permitted sections, takes counts from scoped API responses and uses server-backed filters and pagination. A department or authorization change remounts the workspace and cancels in-flight staff requests.
