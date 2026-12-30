# Phase C1I3E — Queue dashboard and workspace integration

The staff dashboard keeps scheduled appointment statistics separate from walk-in
activity. Queue totals come from a scoped database aggregation over the entire
selected day, rather than a page of ticket results. Dates use Nepal time
(Asia/Kathmandu). The operational department selector changes the same request
context used by the workspace. Facility switching remains subject to existing
facility authorization.

## Authorization matrix

| Workspace | Dashboard behavior |
| --- | --- |
| System Super Admin | Global administration remains separate. Queue statistics require an explicit operational assignment. |
| Hospital administrator | Facility-wide or selected department totals with queue.read; board management requires admin.write. |
| Central Front office | Authorized facility totals; ticket actions require queue.write and existing service checks. |
| Department Front office | Authorized department only, subject to patient access policy. |
| Doctor | Own queue with active practitioner authority and emr.write; My queue links use the existing guard. |
| Nurse and other staff | Existing queue.read scope and patient visibility apply. |
| Patient portal | Separate workspace, without staff dashboard access. |

Module activation and active staff assignments remain mandatory. Department-only
patient visibility requires the existing explicit patient access policy. A queue
permission does not grant longitudinal patient access.

## API

GET /api/v1/queue/dashboard-summary/?date=YYYY-MM-DD returns date, counts,
department breakdowns and practitioner breakdowns. Counts include total, issued,
waiting, called, in_consultation, completed, cancelled and no_show. Requests
use existing facility and department context headers. The endpoint returns
private, no-store responses and contains no patient identifiers. Invalid dates
return 400 and unauthorized scopes return 403. Missing dates default to the
server's local date.

The dashboard discards stale responses when context changes. Empty results
are distinct from loading and service failures. Refresh repeats the scoped
request. Ticket and board links retain their existing route and API guards.

## Acceptance

The synthetic PostgreSQL browser fixture contained two waiting tickets for one
practitioner in Synthetic Medicine. System and hospital administrators and
central Front office saw two. The doctor saw their own two. Department-only
Front office and Nurse without explicit patient grants saw zero. Unassigned
staff saw no queue panel. Switching to Synthetic Surgery or the second facility
showed no queue data. Next-day filtering showed an empty queue. Disabling the
queue module hid queue navigation. Stopping the isolated API produced the
service-error state. Layouts were checked at 320px and 390px.

Evidence is in evidence/c1i3e. All browser data was synthetic and isolated from
hms_db. The standalone HMS_Walk_in_Queue_Design.md was unavailable. Existing
approved queue documentation and the supplied specification guided this work.
No schema migration or new permission is required.

## Verification results

| Check | Result |
| --- | --- |
| Full backend PostgreSQL regression | 789/789 passed |
| Queue and scheduling PostgreSQL regression | 291/291 passed |
| Focused dashboard API tests | 4/4 passed |
| Frontend regression | 79/79 passed |
| TypeScript and Vite build, ESLint | Passed |
| Django checks, migration drift, Python compilation | Passed, no drift |
| Strict OpenAPI validation, git diff --check | Passed |
| Synthetic browser scenarios | Passed as described above |

The test databases were isolated from hms_db. No RBAC synchronization or
existing staff assignment changes were performed.
