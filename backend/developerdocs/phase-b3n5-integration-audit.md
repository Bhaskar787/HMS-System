# Phase B3N5 integration audit

## Scope and decision

Inspection of the current working tree on branch `bhaskar`. No application behavior, permission grants, migrations, queue code or development data were changed. The findings below require approval before implementation. B3N6 and C2 have not started.

## Confirmed findings

| Severity | Location | Synthetic reproduction and consequence | Recommended correction |
| --- | --- | --- | --- |
| High | `patients/views.py:39-50,73-109,196-200`, `patients/selectors.py:62-69,123-131` | Give a department-only registrar read access, select that department, and request another department's patient by UUID or list the directory. Both return the record. Search and detail use facility-wide visibility after checking a department grant. This exposes demographics and potentially contact/identifier data across departments. | Apply the existing department selector to list, search and detail when the actor lacks a facility-wide read grant. Align correction and other consumers with the same rule. Add direct UUID, search and list tests. No schema change expected. |
| High | `patients/admin.py:35-81,176-215` | A staff user with Django view_patientmerge and department registration.read can view merge metadata without registration.read_merge_history. A survivor in scope can expose a source outside that department. A synthetic ModelAdmin permission and queryset probe confirmed this. | Require explicit merge-history authority and apply scope to both patients, including merged records under a reviewed privacy policy. Deny access if either is out of scope. No migration expected. |
| High | `scheduling/scope.py:49-71`, `scheduling/services.py:275-281,416-429`, `portal/lifecycle_services.py:150-157` | Resolve a patient scheduling scope, withdraw portal_link and revoke sessions, then execute cancellation with that stale scope. A synthetic service probe cancelled the appointment. A request authenticated before withdrawal can reach a mutation afterward. This is a stale-request race, not a successful new login after withdrawal. | Serialize portal mutations with account/consent changes and recheck current consent, ownership, session version and account status under a consistent lock order. Test both interleavings for booking and cancellation. No schema expected. |
| Medium | `patients/services.py:39-53`, `patients/views.py:121-139` | Resolve an active facility, deactivate it before registration acquires its facility lock, then register using the stale object. A synthetic service probe created a patient in an inactive facility. | Re-read and require the facility to be active after locking, using the shared active-scope helper where compatible with group lock order. Add transaction tests. No schema expected. |
| Medium | `patients/corrections.py:29-54`, `identity/rbac_catalog.py:148-156,178-179`, `patients/views.py:39-50` | The default Hospital administrator has correction grants but lacks registration.write, which correction scope and PATCH require. A synthetic grant probe confirmed denial. The synthetic browser profile showed no correction action. | Obtain policy approval for the intended prerequisite. Prefer a narrowly scoped correction authorization path if approved; do not silently grant general registration.write. Align UI and API. No schema expected. |
| Medium, UI integration | `portal/lifecycle_services.py:31-45`, `frontend/src/features/auth/AuthProvider.tsx:26-28`, `frontend/src/shared/api/client.ts:17-20` | The frontend sends the staff home department on every request. Portal account status rejects any department header, even for a facility-wide grant. Synthetic service probes confirmed the same grant succeeds without the header and fails with it. | Keep the facility-wide grant requirement and define explicit facility-wide action context. Align header behavior and UI messaging. Test department-only denial and facility-wide success. No schema expected. |

No critical finding was established. The first three findings merit priority before broader rollout. Low severity and future enhancements include clearer unavailable-action explanations and a centralized, tested scope adapter where existing selectors differ. Avoid general-purpose permission or deletion abstractions.

## Lifecycle authorization matrix

Default roles below describe the code catalog. Customized grants may differ. Active assignments, validity dates, revocation, module flags and the model-specific checks remain authoritative. System superuser privileges are not a substitute for explicit merge or practitioner grants where services require them.

| Operation | Required authority | Default / scope |
| --- | --- | --- |
| Facility deactivate / restore | System administrator | System superuser; facility dependencies checked |
| Department deactivate / restore | admin.write and management scope | Hospital administrator; facility-wide administration |
| Staff suspend / reactivate / depart | admin.write and delegated staff management | Hospital administrator; delegated facility/department, protected accounts excluded |
| Schedule deactivate / restore, slot block / unblock | appointments.manage_schedule_lifecycle or appointments.manage_own_schedule_lifecycle | Hospital administrator in scope, Doctor for own eligible practitioner only |
| Practitioner setup | admin.write or appointments.manage_own_setup | Hospital administrator in scope, Doctor for own setup |
| Portal suspend / restore | portal.manage_account_status | Hospital administrator, explicit facility-wide grant |
| Consent withdrawal / replacement | registration.manage_consent and registration.write | Front office, facility or authorized department with patient relationship |
| Assisted recovery | portal.recover_account and registration.write | Explicit active staff authority; no default role grant, facility-wide recovery checks |
| Patient identity correction | registration.write and registration.correct_patient | Hospital administrator has correction grant; write prerequisite mismatch noted above |
| Identifier correction | registration.write and registration.correct_patient_identifier | Hospital administrator has correction grant; duplicate checks |
| Contact correction | registration.write and registration.correct_patient_contact | Hospital administrator has correction grant; facility-wide only |
| Correction history | registration.read and registration.read_correction_history | Hospital administrator; scoped, masked history |
| Duplicate review | registration.read and registration.review_duplicates | Front office / Hospital administrator, scoped |
| Merge request and approval | registration.read and registration.merge_patient | Hospital administrator, explicit facility-wide grant for both distinct actors |
| Merge history | registration.read and registration.read_merge_history | Hospital administrator, explicit facility-wide grant |
| Merge reversal / hard deletion | No executable policy | No default grant or endpoint |

### Related authority and scope

| Operation | Authority and boundary |
| --- | --- |
| Staff directory and role delegation | admin.write, active management scope; ordinary administrators may delegate only approved roles without additional privileged grants. System administrators control global role definitions and privileged assignments. |
| Registration and ordinary patient edits | registration.write; facility-scoped registration. Patient read/search requires registration.read. The department visibility defect above applies to read paths. |
| Portal authentication | Patient ownership, active account and consent checks; no staff RBAC grant substitutes for patient verification. |
| Appointment operations | appointments.read / write and applicable action permissions; doctor-only actions additionally bind to the assigned practitioner. Patient actions bind to the verified account and configured facility. |
| Module configuration | Administrative permission and facility scope; enabling a module does not confer a role or restore suspended records. |
| Django Admin | Django model permissions and applicable HMS scope checks; read-only protected models cannot be changed or deleted there. Merge metadata has the exception documented above. |

## Dependencies and transitions

| Record | Transition | Dependencies and preservation |
| --- | --- | --- |
| Facility | active ↔ inactive | Active departments, staff, assignments, practitioners, schedules, appointments/holds and portal configuration can block deactivation. Restore does not revive other records. |
| Department | active ↔ inactive | Active staff, practitioner associations, schedules, appointments/holds and assignments can block deactivation. |
| Staff | active → suspended; suspended → active; departure terminal | Account status controls sessions; departure revokes roles and checks appointments. Reactivation requires current roles and does not restore revoked ones. Protected administrators remain governed by delegation. |
| Schedule / slot | active ↔ inactive; unblocked ↔ blocked | Check unresolved bookings/holds, preserve historical appointments and deadlines; restoring schedules generates eligible future slots. |
| Patient | active → merged through two-person approval | Same facility; unresolved appointments, holds, conflicts and source portal accounts block merge. Preserve UUIDs, UHIDs and history. No ownership transfer. |
| Portal account | active ↔ suspended | Independent ownership and consent checks; sessions revoked on transitions. Contact correction invalidates ownership and credentials. |
| Consent | granted → withdrawn; replacement is a new record | portal_link withdrawal blocks portal access; treatment_and_data withdrawal is recorded for review. Preserve history. |
| Appointments | booked → checked in / cancelled / no-show per eligibility | Historical session deadline retained; no-show grace period and Nepal date rules enforced. |

## Confirmation and integrity

Shared lifecycle receipts are random, hashed, bound to actor, resource, action, facility and department, expire after five minutes, and are consumed under a row lock with a current state digest. Reauthorization occurs on consumption. Password reauthentication applies to facility transitions, staff departure, portal account/consent actions, sensitive corrections and both merge actors. Schedule transitions use reason and confirmation without password reauthentication. Existing tests cover replay, expiry, permissions and concurrent consumption; the stale portal scope probe shows that request-time authentication alone is insufficient for all subsequent mutations.

PostgreSQL row locks serialize booking and schedule lifecycle operations. Protected foreign keys and append-only model controls preserve history through application workflows. Privileged SQL can bypass Django model methods and ORM PROTECT behavior, although database foreign keys still apply. Review database access separately. Existing migration dependencies order the patient, identity, core and scheduling relationships; do not migrate the development database as part of an audit.

## Permanent deletion eligibility

| Model family | Importance and dependencies | Current alternative | Future restriction and audit |
| --- | --- | --- | --- |
| Facility / Department / FacilityModule | Organizational and operational references | Deactivate, restore, module switch | No manual hard deletion; retain configuration and audit |
| User / StaffProfile / PractitionerProfile / RoleAssignment | Identity, protected assignments, appointments, audit | Suspend, depart, revoke | No manual hard deletion; protect privileged identities |
| Patient / contacts / identifiers / addresses / relationships | Identity and clinical links | Correct, restrict, merge | No manual hard deletion; preserve identifiers and history |
| Consent / correction history / merge and merge request | Evidence and historical references | Withdraw, append correction | Immutable evidence; no manual hard deletion |
| DoctorSchedule / Slot / Appointment / BookingRequest | Booking history and dependencies | Deactivate, block, cancel, expire | No manual hard deletion; retain historical deadlines |
| PatientAccount / assisted verification / synthetic provenance | Ownership and security | Suspend, revoke, reverify | No manual hard deletion; preserve provenance |
| OTP challenges / abuse buckets / lifecycle receipts / token blacklist | Operational security state | Expire, consume, blacklist | Only separately approved retention cleanup with expiry checks and audit |
| SecurityAuditEvent | Security evidence | Protected history | No ordinary deletion, including by superusers |

The hard-delete policy registry is empty. No generic endpoint or permission is proposed.

## Frontend integration

Synthetic browser verification used a separate database and loopback servers. Staff sign-in, dashboard, patient directory, action menu and profile rendered. The default administrator could see duplicate review and correction history but had no correction action. The portal department-header issue above needs an end-to-end browser regression after policy approval. The shared confirmation dialog prevents duplicate submissions, displays blockers and refreshes after success. Session clients reset requests on scope changes. Backend authorization remains authoritative.

## Architecture and scope rules

Reuse active role selectors, patient department visibility and lifecycle receipts. Patient search and detail currently duplicate visibility rules, while Admin and merge services have separate implementations. Consolidation should preserve the special treatment of merged and restricted records. A selected department is a request context, and a facility-wide grant must be checked explicitly when required. RBAC synchronization preserves groups marked customized. Do not add grants without approval.

## Proposed implementation sequence

1. Approve the high findings and the correction prerequisite policy. Add failing direct API/Admin and stale-scope tests first.
2. Apply narrow query and authorization fixes. Establish a consistent portal mutation lock order and test concurrent withdrawal and cancellation/booking.
3. Resolve facility registration locking and frontend facility-wide action context. Test authorized and denied cases in a synthetic browser.
4. Run full regression, fresh and upgrade migrations, schema checks and frontend checks on disposable PostgreSQL. Review before any policy changes or C1/C2 work.

## Development migrations

Use a separately named disposable PostgreSQL database and explicit settings. Run `manage.py migrate` on a fresh database, then rehearse the previous migration state and upgrade in another disposable database. Run `manage.py makemigrations --check --dry-run` before proposing schema changes. Never run audit migrations against `hms_db`.

## Verification

| Check | Result |
| --- | --- |
| Full backend | 593 passed in 257.174 seconds |
| Focused concurrency | 13 passed |
| Synthetic issue probes | 6 passed, confirming observed behavior; temporary tests outside repository |
| Frontend | 68 passed |
| Frontend build / TypeScript / lint | Passed |
| Django system check / migration drift | Passed / no changes |
| Strict OpenAPI validation | Passed |
| Python compilation | 202 files compiled in memory |
| Fresh PostgreSQL migration | Passed |
| Upgrade migration | Passed, schema-only rehearsal |
| Browser | Synthetic staff sign-in, dashboard, directory, action menu and profile verified on isolated loopback servers |
| Git diff check | Passed |

All database verification used a separate PostgreSQL instance. No development database was accessed. The first focused run used an incorrect test class label and was rerun successfully with the corrected label. Browser verification covered the paths described above, not every lifecycle action.
# B3N5A correction and policy decision

The department policy in the original findings below has been superseded.
Patients remain facility-level identities. Department-only general access is
denied until an explicit, audited and revocable access grant workflow is approved
and implemented. Registration authorship and visit history confer no access.
The proposed model, issuer, permission and expiry policy are documented in
[Patient authorization](patient-authorization.md). No grant workflow or RBAC
changes have been deployed.

Merge Admin now requires Django view permission and facility-wide merge-history
and registration-read permissions, and excludes restricted patients on either
side. Merge requests remain unregistered in Admin. Portal cancellation locks the
account before rechecking current consent, ownership and session generation.
The three medium findings remain open for a later phase.

## B3N5A verification

The three high findings are resolved for the approved fail-closed policy.
Repeated synthetic probes covered department and facility access, direct UUID
and Admin URLs, restricted and merged patients, and both cancellation/withdrawal
lock orderings. The focused security suite passed 10 tests and the PostgreSQL
concurrency suite passed 19. The full backend suite passed 603 tests and the
frontend suite passed 68. Synthetic browser sign-in confirmed facility directory
access and a permission denial for the department-only account.

Fresh and upgrade migrations, Django checks, migration drift checks, strict
OpenAPI validation, Python compilation, frontend build and lint, and
`git diff --check` passed. No B3N5A migration or grant was added. The development
database was not used for verification.


## B3N5B verified corrections

The three medium findings above are resolved. Registration now rechecks the
locked facility before allocating a UHID. Facility lifecycle actions take the
facility lock before actor validation. Both PostgreSQL orderings were tested,
including OTP completion after deactivation.

The approved default Hospital administrator grant adds registration.write.
The reviewed uses are registration and correction, consent management, and
assisted portal recovery. Consent still requires registration.manage_consent;
recovery still requires explicit facility-wide portal.recover_account.
Correction-specific permissions, reasons, confirmation and reauthentication
remain enforced. Customized role grants are preserved. No other default role
grant changed. Synchronization was exercised only in disposable tests.

Portal account management checks the facility-wide grant even when a valid
department is selected. The frontend uses facility context for those requests.
Invalid or conflicting headers, revoked authority and mismatched confirmation
resources are rejected. Department-scoped consent requests retain their context.

Verification passed 614 backend tests, 69 frontend tests, 10 new B3N5B tests
plus the OTP regression, and 22 PostgreSQL concurrency tests. The B3N5A
security regressions also passed. Fresh and upgrade migrations, Django checks,
migration drift, strict OpenAPI validation, compilation, TypeScript, build,
lint and git diff checks passed. Synthetic browser verification covered
administrator correction controls, portal status and department-only denial.
No new migration was required. The development database was not used.

B3N5C remains a proposal. See [Patient authorization](patient-authorization.md)
for the proposed grant and request models, permissions and approval workflow.
