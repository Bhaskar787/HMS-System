# Phase C1I2 — Queue and token integration audit

## Scope and decision

Inspection and approval checkpoint following merge `992e233` and GitLab main
`fe1ea00`. The queue app is present alongside the existing modular monolith.
No application fixes, permission synchronization, migrations or writes to
`hms_db` are part of this audit. Findings below are source-confirmed unless
identified as a risk requiring a concurrency or deployment probe. No clinical
encounter or EMR implementation is approved by this report.

## Findings

| Severity | Finding | Evidence and impact |
|---|---|---|
| High | Department and patient-grant scope is incomplete | Queue permission classes validate the request context, but `issue_ticket` uses facility-only `visible_patient_queryset` and accepts a practitioner across the facility. The create and next-session endpoints do not validate the target department against the caller's scope. Ticket lists filter the selected department when present, but use the facility-only patient selector rather than explicit patient access grants. Department-scoped roles can therefore reach patient or session data outside their authorized department. |
| High | Booking versus ticket issuance can race | Booking locks the practitioner and patient in `scheduling.services.book`. Ticket issuance takes a different PostgreSQL advisory lock and checks appointments without taking those same locks. Concurrent requests can both observe no conflicting record and create a booking and a ticket for the same patient, practitioner and day. The individual table constraints cannot enforce the cross-table rule. A controlled two-connection PostgreSQL probe reproduced both records being created. |
| High | Walk-in eligibility and lifecycle are not coordinated | `walk_in_sessions` checks schedule and staff activity but does not enforce all the active user, facility, department and current doctor-role checks used by `eligible_slots`. Ticket issuance does not lock eligibility rows. Schedule lifecycle dependency inspection covers appointments, not active walk-in tickets. A suspended practitioner or deactivated schedule can retain actionable tickets. |
| High | Board administration is facility-wide after a scoped permission check | `DisplayBoardViewSet` checks `admin.write` but lists and mutates all boards of the facility without checking the board's department. The queue Admin read-only base also lacks a department lookup for both registrations. Department-only grants can expose or manage other departments' resources. |
| High | Queue Admin does not apply patient privacy filtering | The read-only ticket Admin inherits a facility-only queryset. It displays patient relations without excluding restricted or merged patients or enforcing department grants. Read-only access does not prevent disclosure. |
| Medium | Public ticket page calls the board endpoint | `PublicTicketPage.tsx` is identical to `PublicBoardPage.tsx` and calls `fetchBoardData` with the ticket code. The QR route therefore requests the wrong endpoint and may put the bearer ticket code in board-request logs. The correct `fetchTicketStatus` client already exists. |
| Medium | Lifecycle audit coverage is incomplete | Ticket API actions record security events after the service transaction, so a failure writing the event can leave a committed change without its event. The nightly bulk no-show update has no per-ticket audit event. Board create, update and code rotation do not record corresponding security events. |
| Medium | Token and public status semantics need clarification | Ticket codes use 9 random bytes (72 bits) and have no expiry or revocation endpoint. Board codes use 18 random bytes (144 bits), can be rotated or disabled. Public ticket status remains available after completion or cancellation while the module is enabled. Its queue calculation mixes a practitioner's sessions for the day, although token numbers restart per schedule. Concurrent status changes can also invalidate the list index used for people-ahead calculation. |
| Medium | Portal and scheduled visits are not one queue | Scheduled check-in and consultation transitions remain in scheduling. The board combines counts and display labels, but the doctor queue controls walk-in tickets only. Patient portal discovery uses timed slots and does not provide walk-in status or tickets. No shared clinical encounter exists. |
| Medium | Frontend verification misses queue flows | The 76 frontend tests do not directly exercise queue pages. Desk session lookups can resolve out of order after changing doctor, and manual refreshes lack the cancellation protection of filter effects. A failed session fetch is presented as no availability. Doctor refreshes can overlap. Busy controls help but do not replace server idempotency. |
| Low | Documentation and My Access expectations differ | The architecture overview still describes queue management as future work. The frontend test explicitly expects My Access only for system superusers, matching current navigation and the later sidebar request. B3A originally required ordinary authenticated staff visibility. Confirm the intended policy before changing visibility or tests. |

## Architecture alignment

Queue owns walk-in tickets and boards, scheduling owns timed appointments and
slots, identity owns role assignments, and patients owns identity and privacy.
Cross-app lookups use selectors in several places, consistent with ADR-001.
Queue currently accesses the common facility visibility selector rather than
the explicit department-authorized patient selector. The report's architecture
overview should be updated after the integration decisions are approved.

## Authorization matrix

All authenticated routes require the queue module and an effective permission.
Actual grants depend on customized roles, active staff, validity dates and
facility context. Default matrix entries below are not grants to existing users.

| Actor | Current behavior | Boundary to verify or correct |
|---|---|---|
| Front office | Default queue read/write, desk issue, check-in, cancel and print | Enforce target department and patient grants on every operation |
| Doctor | Default queue read, own queue actions require `emr.write` and an active Doctor practitioner profile | Recheck scoped role and practitioner eligibility; no other doctor's queue |
| Nurse | Default queue read, no queue write | No desk mutation; confirm patient-grant filtering |
| Hospital administrator | Default `admin.write` allows board management; no default queue read/write in matrix | Require board target scope; no implied clinical write |
| IT administrator | Default `admin.write` allows board management, no default clinical queue access | Confirm whether board administration is intended for IT |
| System Super Admin | Existing global permission helper grants catalog permissions when active and eligible | Facility selection and module checks still apply. Superuser helper can allow operations without an HMS staff profile. Review this existing global policy before expanding access |
| Patient portal | No staff queue API access by design | Patient portal has separate ownership and consent controls |
| Anonymous display / QR | Secret-code GET endpoints, no login, per-IP throttles | Treat codes as bearer credentials and minimize retention and logging |

Two synthetic PostgreSQL API probes reproduced a department-scoped front-office
user issuing a ticket in another department and a department-scoped hospital
administrator changing a board in another department.

Django Admin registrations are read-only and inherit Django model view
permission checks plus HMS checks. The shared base does not establish a
per-record department constraint unless configured. No Admin mutation is intended.

## Queue transition matrix

| From | Action | To | Conditions |
|---|---|---|---|
| None | Issue | Waiting or issued | Active walk-in session within lookahead and capacity, before cutoff. Same-day issue is immediately waiting |
| Issued | Check in | Waiting | Session day or later and before stored session end |
| Issued / waiting | Cancel | Cancelled | Reason required through API. Number is not reused |
| Waiting | Call next | Called | Doctor has no called or in-consultation ticket today |
| Called | Send back | Waiting | Increment recall count |
| Called | Start | In consultation | Own doctor only |
| In consultation | Complete | Completed | Own doctor only |
| Issued / waiting / called | Nightly no-show | No-show | Session date before Kathmandu today |
| Completed / cancelled / no-show | No normal transition | Unchanged | Historical records retained |

Tokens start at one per schedule per day, not per hospital or doctor.
Capacity is session minutes minus cutoff, divided by minutes per patient.
Cancelled tickets release capacity but numbers remain reserved. Other terminal
statuses count toward issued capacity. The nightly job can be run repeatedly,
but has no per-ticket audit. No explicit skipped status exists. Recall uses send
back. Multiple sessions on one day can produce the same display token.

## Database and concurrency

PostgreSQL unique constraints protect schedule/date/token and active
patient/practitioner/date within the ticket table. Issuance serializes token
allocation with an advisory transaction lock per practitioner. Individual
transitions lock ticket rows. Booking uses a practitioner row lock, eligibility
locks and a patient row lock. These lock protocols do not serialize cross-table
issuance with booking. Schedule and practitioner lifecycle changes need a shared
lock order with both workflows. Existing tests cover sequential duplicate
rejection and transition rules. A dedicated cross-workflow concurrent probe is
still required before claiming the race is reproduced at runtime.

## Public endpoints and privacy

Board payloads show doctor names, room, token labels, session-related counts
and appointment times. They omit patient names, UHIDs and contact details.
Public ticket payloads show the ticket token, doctor, department, room, session
and estimated wait. They omit patient identifiers. Printed staff slips contain
patient name and UHID and must be handled as confidential. Public GETs set
`Cache-Control: no-store` on successful responses and use per-IP DRF throttles.
Rate limits depend on cache deployment and proxy configuration. A board is
unavailable when disabled or its department or queue module is inactive.
Rotating a board code invalidates its old link. Ticket codes have no equivalent
expiry or revocation. Use TLS and redact URL paths in access logs.

## Frontend and scheduling integration

Routes include the desk, own doctor queue, board administration, public board
and QR ticket page. The desk uses the shared authenticated API client and
permission-aware controls. Public requests omit authentication. The board
polls and stops on 404. Queue UI needs dedicated tests for scope, loading,
network failures, stale responses, double submissions, responsive layouts and
the QR route. The QR page defect is confirmed by file comparison.

Timed slots exclude walk-in schedules during generation and portal discovery
uses available slots. Booking checks existing active walk-in tickets and
issuance checks existing appointments. Cancellation and rescheduling retain
appointment history. Queue lifecycle dependencies and practitioner suspension
need the coordination described above. Portal users have no walk-in booking
or ticket-status integration beyond public QR links.

## Future clinical encounter contract

Keep appointment and walk-in state machines as owners of arrival and queue
state. Introduce one future clinical encounter per source visit, identified by
an immutable source type and source ID with a database uniqueness constraint.
Both start paths should lock and revalidate the source, practitioner, patient,
facility and department, then create or retrieve the same encounter atomically
and transition the source to in-consultation. Complete the encounter and source
under the same transaction, with an idempotency key and audit event. Preserve
patient UUID, original source references and historical timing. Define failure,
replay and cancellation rules before implementation. Do not infer encounter
ownership from a public token. No C3A code is introduced here.

## Recommended approval sequence

1. Approve a shared lock order and cross-workflow concurrency tests. Align
   queue eligibility with scheduling and define active-ticket blockers for
   schedule deactivation, staff suspension and department closure.
2. Approve department-aware queue selectors and mutation scope checks using
   existing explicit patient grants. Scope board administration and Admin
   querysets. Decide whether board management needs a dedicated permission.
3. Approve atomic audit events for ticket, board and automated transitions.
   Decide ticket link lifetime, revocation, token uniqueness across sessions,
   and the intended no-show policy for called tickets.
4. Fix QR routing and stale UI responses. Add queue frontend tests and public
   privacy probes. Confirm the My Access policy and whether portal walk-in
   status is in scope.
5. Review the encounter contract and separate clinical authorization before
   approving C3A. Preserve customized role grants during any later RBAC sync.

## Verification

| Check | Result |
|---|---|
| Full backend suite | 748/748 passed on fresh disposable PostgreSQL |
| Queue and scheduling-session tests | 112/112 passed |
| Focused portal, scheduling and identity security tests | 116/116 passed |
| Synthetic department-scope probes | 2/2 reproduced unauthorized operations |
| Controlled PostgreSQL booking/ticket interleaving | 1/1 reproduced duplicate cross-workflow records |
| Frontend | 76/76 passed |
| TypeScript and Vite build | Passed |
| ESLint | Passed |
| Django system checks | Passed |
| Migration drift | None, checked offline |
| Fresh PostgreSQL migrations | Passed during test database creation |
| Git diff check | Passed |

The first full run inherited the local development OTP provider and failed
(748 tests, 29 failures and 29 errors). The clean rerun used a temporary
settings module with the provider unset, retaining the tests' explicit
provider overrides. No application settings were changed. Test databases used
unique `hms_otp_dev_c1i2_*` names and were removed by the test runner. The
focused runs overlap the full suite and are not additive. The synthetic probes
are temporary audit scripts outside the repository.

## Approval questions

- Should board administration remain under `admin.write`, or should a dedicated
  queue board permission be proposed with explicit default role grants?
- Should public ticket links expire or be revoked on completion/cancellation?
  What retention window and recovery process should apply?
- Should token numbers be unique per doctor per day or remain per session?
  How should repeated labels be displayed across sessions?
- Should a called ticket become a no-show overnight, and should appointment
  grace-period rules apply to walk-ins? Who may resolve an active ticket before
  schedule deactivation?
- Should the patient portal expose walk-in status through authenticated
  ownership checks in a later phase? Should My Access remain superuser-only
  in navigation or return to the earlier ordinary-staff visibility policy?
- Which clinical permission and independent authorization rules should govern
  future encounter creation and completion? Approve the shared locking and
  idempotency contract before starting C3A.

The audit ends at the approval checkpoint. No application fixes, new
permissions, migrations, commits or pushes were made.

## C1I3B follow-up

The original booking/ticket race was reproduced in the audit above. C1I3A
introduced shared practitioner locking; C1I3B consolidates conflict detection
and verifies competing booking, rescheduling and walk-in operations on
independent PostgreSQL connections. See
[visit integrity](phase-c1i3b-visit-integrity.md) for the policy and results.
Schedule lifecycle dependencies and public QR behavior remain separate work.

## C1I3C queue lifecycle integration

C1I3C adds unresolved walk-in lifecycle and merge blockers and revalidates doctor queue authorization. See [queue lifecycle](phase-c1i3c-queue-lifecycle.md).
