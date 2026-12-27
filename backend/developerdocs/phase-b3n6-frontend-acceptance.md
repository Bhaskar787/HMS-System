# Phase B3N6 frontend acceptance

## Scope

Reviewed the architecture, developer guides, routes, navigation, authorization,
API contracts and existing lifecycle interfaces. This phase changes frontend
integration and documentation only. Backend permissions and lifecycle policies
remain authoritative. No changes were made to queue or Phase C1.

## Confirmed issues and corrections

- The department-access route and navigation now share a permission gate.
  The patient directory no longer remains selected on the department-access route.
- Authorization context changes reset pending staff requests and remount the
  workspace. Staff permissions and patient views are revalidated on focus and
  periodically. Failed patient reads clear displayed data and drafts.
- Lifecycle confirmation clears passwords on stale or expired review and offers
  a fresh preview. Duplicate submission remains guarded.
- Facility switching now shows feedback after the workspace remounts.
- Access requests retain the selected reason when opening confirmation.

## Verification

| Check | Result |
| --- | --- |
| Backend regression on disposable PostgreSQL | 632/632 passed |
| Frontend regression | 73/73 passed |
| TypeScript, build and lint | Passed |
| Django system checks | Passed |
| Migration drift | No changes detected |
| Strict OpenAPI validation | Passed |
| Python compilation and git diff --check | Passed |

Browser tests used synthetic accounts and a dedicated local PostgreSQL database.
No real SMS or staff invitation email was sent. The development database was
not modified. Backend and frontend automated suites are separate from browser
acceptance checks.

## Role-based browser matrix

| Role | Observed |
| --- | --- |
| System superuser | My access and facility management visible; switched synthetic facilities and verified feedback. |
| Facility-wide hospital administrator | Requested access; a different authorized account approved it. Revocation required confirmation and history refreshed. |
| Department administrator | Direct patient access denied without a grant and allowed with an active grant; approval and revocation controls absent. |
| Front office | Staff-management navigation absent. |
| Doctor | Own setup and clinic sessions visible; staff management absent. |
| Nurse | Patient access and staff-management navigation absent. |
| Ordinary staff | Patient and staff management navigation absent. |
| Patient | Synthetic OTP login and appointment navigation verified. |

Additional walkthroughs covered patient correction preview and cancellation,
portal consent display, staff suspension preview and cancellation, and schedule
deactivation/restoration and slot blocking/unblocking. Browser checks used
separate synthetic identities for independent approval.

## Limits

Browser coverage did not include a completed merge, consent withdrawal and
replacement, destructive staff lifecycle execution, expiry at a timed boundary,
concurrent requests, or exhaustive responsive layouts. Those workflows require
further browser acceptance where applicable. Automated backend regression covers
the underlying policy checks; frontend tests include permission scope and
confirmation guard checks. Periodic UI revalidation is not immediate revocation.
The server must reject unauthorized requests on every operation.

## Phase files

Frontend changes cover the workspace and route guards, authentication scope and
refresh, patient directory/profile/access views, lifecycle confirmation and
facility management feedback. Tests include `phase-b3n6.test.mjs` and an update
to `phase3e-access.test.mjs`. Related developer guides link to this report.

No migrations, permission changes, new lifecycle policies, commits or pushes
were made in this phase.

### Files edited for B3N6

- `frontend/src/app/AuthenticatedLayout.tsx`
- `frontend/src/app/RouteGuards.tsx`
- `frontend/src/app/router.tsx`
- `frontend/src/app/workspaceAccess.ts`
- `frontend/src/features/auth/AuthProvider.tsx`
- `frontend/src/features/auth/access.ts`
- `frontend/src/features/administration/pages/FacilityManagementPage.tsx`
- `frontend/src/features/patients/pages/PatientDirectoryPage.tsx`
- `frontend/src/features/patients/pages/PatientProfilePage.tsx`
- `frontend/src/features/patients/pages/PatientAccessPage.tsx`
- `frontend/src/features/patients/PatientLifecyclePanel.tsx`
- `frontend/src/shared/components/LifecycleConfirmationDialog.tsx`
- `frontend/tests/phase3e-access.test.mjs`
- `frontend/tests/phase-b3n6.test.mjs`

Documentation updates are in this report, `frontend-integration.md`,
`workflows.md`, `patient-authorization.md`, `record-lifecycle.md`,
`scheduling-security.md`, `reference/default-role-permissions.md`,
`development-progress.md` and `README.md`.
