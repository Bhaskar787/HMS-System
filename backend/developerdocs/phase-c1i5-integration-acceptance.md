# Phase C1I5 — Queue integration acceptance

## Result

The existing queue and scheduling architecture remains in place. The full
backend suite passed 805 tests, queue and scheduling passed 307, and the
frontend passed 79. Three new PostgreSQL race tests account for the increase
from 802 and 304. No new migrations or permissions were introduced.

## Integration matrix

| Area | Verification | Result |
| --- | --- | --- |
| Patient registration, identity and duplicate checks | Automated patient and queue suites | Passed |
| Doctor setup, schedule creation and slot generation | Automated scheduling and identity suites | Passed |
| Counter booking, portal booking, check-in, consultation, completion, cancellation, rescheduling and no-show | Automated scheduling and portal suites | Passed |
| Shared patient identity, separate appointment and ticket records | Cross-workflow conflict tests | Passed |
| Different practitioners, capacity and non-reused tokens | Queue and scheduling tests | Passed |
| Schedule retirement, patient merge, staff departure and suspension | Lifecycle dependency tests | Passed |
| System admin, facility admin, central and department staff, doctor, nurse and unauthorized callers | Existing scoped authorization and frontend tests | Passed |
| Public ticket, board privacy, rotation, disabled links and future or terminal status | Automated API tests; synthetic browser ticket and board checks | Passed |
| Audit success, rollback, redaction and authorization | Transactional audit tests | Passed |
| Dashboard, filters, session handling and route guards | Frontend regression and synthetic dashboard inspection | Passed |
| Network failures, rate limits, session expiry and switching | Automated coverage and source review; no live fault injection | Partial browser coverage |

The full suite includes patient portal and lifecycle tests. The live browser
run used synthetic staff and records only. Portal OTP booking, future-day
check-in, no-show and all role variants were exercised by automated tests,
not every one through the browser. The senior-approved standalone queue design
file was not present in the repository; C1I2–C1I4B reports and the implemented
architecture were used for the review.

## Security and concurrency

Existing facility and department scopes, independent patient privacy grants,
practitioner ownership, and lifecycle dependency checks remain authoritative.
System superuser status does not supply operational queue permissions.
Customized role grants were retained in an isolated synchronization rehearsal.

New PostgreSQL races cover parallel issuance with unique token numbers,
competing call-next requests with one active call, and cancellation racing
reissue without duplicate active visits. Existing tests cover simultaneous
scheduled and walk-in booking, booking conflicts, lifecycle changes, audit
rollback and repeat-safe no-shows. Direct SQL remains outside service locks.

The browser exposed overflowing audit filters at 320px. The audit card now
constrains its grid and keeps the table inside its horizontal scroll area.
The corrected document width was 320px at a 320px viewport. No authorization
or business rules changed.

## Browser evidence

[Evidence directory](evidence/c1i5/) contains synthetic screenshots of the
dashboard, counter booking, walk-in issuance, doctor consultation, public
ticket, audit detail, narrow audit view and TV board. Browser interactions
verified issuance, cancellation, call, send-back, start, completion, decoded
QR navigation, board creation/rotation/deactivation, and audit filtering and
details. Cursor pagination was exercised in C1I4B and remains covered by the
automated suite. Ticket layouts were inspected at 320px, 390px and 768px;
the board was inspected at 1920px and the default desktop viewport was used
for staff workflows.

A browser print request was attempted. The embedded browser blocked further
interaction while printing and did not expose a verifiable preview. No
physical printer or PDF output was verified.

## Manual printing acceptance

1. Issue a synthetic ticket at the walk-in desk and open its ticket slip.
2. Choose Print ticket. Confirm the operating system print dialog opens.
3. Select Save as PDF or an approved test printer and inspect the preview.
4. Check token, date, Nepal time, department, room, fee and QR legibility.
5. Confirm the slip fits the intended paper size without clipping, extra
   blank pages or visible browser navigation. Scan the printed QR on a device
   that can reach the configured public frontend origin.
6. Confirm the QR opens the matching ticket, then cancel the test ticket.
   Avoid printing real patient data during acceptance.

## Database and checks

Fresh PostgreSQL migration and two upgrades passed. The upgrade targets were
scheduling 0008 before queue creation and the two scheduling 0009 branches
with 0010 before their 0011 merge. Each upgraded database had 146 validated
foreign keys. Customized RBAC synchronization was verified in each upgrade
database. The fresh database used only synthetic fixtures. Migration drift
was absent. Django checks, strict OpenAPI validation, compilation, TypeScript,
build, lint and git diff --check passed.

## Local acceptance

Use a dedicated disposable PostgreSQL database and synthetic accounts. Apply
migrations, run sync_rbac, and enable the queue module in that test facility.
Use a facility-wide Front office account for issuance, an assigned Doctor
for the doctor queue, and a Hospital administrator with admin.write for
boards. Verify the relevant permissions and department context in the
current session. Set VITE_PUBLIC_FRONTEND_URL to the reachable frontend
origin for QR testing. Never use production credentials or real patient data.
Run the test suite with the local OTP provider and staff email delivery
disabled. See [setup](setup.md) and [testing](testing.md).

## Clinical encounter readiness

Queue tickets and appointments retain distinct historical records and share
patient identity and conflict checks. A future encounter can reference the
originating record, with source-specific uniqueness and transactional
creation. Clinical ownership, encounter states, handover and consent
requirements need separate approval. No encounter, laboratory or billing
implementation is included here.
