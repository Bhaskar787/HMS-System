# Phase C1I6 — Queue handover and development freeze

## Status and sources

The queue integration is ready for local development. C1I5 recorded 805 backend,
307 queue/scheduling and 79 frontend passing tests. These are prior results.
See [C1I5 acceptance](phase-c1i5-integration-acceptance.md) for evidence and
[the original architecture](HMS_Backend_Architecture_and_API.md) for system scope.
The standalone senior-approved queue specification was unavailable in the
repository. The implemented code and C1I2–C1I5 reports are the basis of this
handover. This freeze covers documentation only.

## Architecture

```text
React desk / doctor / board administration
             | JWT + facility / optional department
             v
       DRF views -> scoped selectors + shared HMS RBAC
             |                   |
             v                   v
      queue services <-> scheduling visit conflict checks
             |  PostgreSQL transactions and locks
             v
  WalkInTicket -> patient UUID / practitioner / DoctorSchedule
       |          facility + department
       +-> SecurityAuditEvent (same transaction)
       +-> secret public code -> read-only ticket status
  DisplayBoard -> department -> secret read-only board URL
```

DoctorSchedule distinguishes appointment sessions with slots from walk-in
sessions with capacity and a cutoff. A WalkInTicket references the patient,
practitioner, schedule, facility and department. It snapshots the session
start, end and room. Its token is local to a session and date. A DisplayBoard
belongs to a department and has an independently rotatable public code.

The next-session selector looks from today through seven days ahead, checks
weekday and validity dates, active practitioner eligibility, remaining capacity
and the cutoff. Issuance at or after session end minus the configured cutoff
is rejected. Cancelled tickets release capacity. Token numbers increase from
the highest issued number, including cancelled tickets, and are not reused.
Same-day issuance starts in waiting; future-day issuance starts in issued.

```text
issued --check in on eligible day--> waiting --call--> called
                                      ^              |
                                      +--send back---+
                                                     |
                                                   start
                                                     v
                                              in consultation
                                                     |
                                                  complete
                                                     v
                                                 completed
issued / waiting --cancel--> cancelled
prior-day issued / waiting / called --nightly job--> no-show
```

Only the assigned practitioner operates the doctor queue. Calling order is
session start, recall count, priority presence, then token number. Priority
reasons are elderly, disabled and pregnant. Only one called or in-consultation
ticket can be active for the doctor at once. Sending back increments recall
count. In-consultation tickets are not automatically marked no-show.
The no-show management command runs after midnight Kathmandu time via an
external scheduler; reruns leave terminal records unchanged. Scheduled
appointments retain their own lifecycle and session-end grace rules.

## Identity, integrity and audit

Patient UUID is the identity key and UHID is the display identifier. The
shared visit conflict check prevents an active appointment or walk-in for the
same patient, practitioner and Kathmandu date. Different practitioners may
see the same patient. Live booking holds count; terminal history remains.
Practitioner locks serialize booking and issuance. A practitioner advisory
transaction lock serializes token allocation and calls. Unique constraints
protect session/day/token and active patient/practitioner/day tickets.
Patient and ticket row locks protect transitions. Database constraints do not
replace the cross-table service protocol for direct SQL or future writers.

Successful mutations and their redacted SecurityAuditEvent writes share the
transaction. Failure events are recorded separately after rollback. Public
boards show token labels, doctors and rooms without patient identifiers.
Public ticket status uses a secret code and omits patient identity. Treat
links as sensitive, rotate board codes when exposed and avoid logging URLs.
Dashboard counts are scoped separately from appointment statistics.

## Authorization matrix

| Actor | Default or required access | Boundary |
| --- | --- | --- |
| System Super Admin | Global system administration | Operational access requires active staff and explicit applicable role grants |
| Hospital administrator | queue.read by default; admin.write for boards | Facility-wide or assigned department; no default queue.write |
| Department administrator | Existing role with relevant grants | Only assigned department; no facility-wide authority |
| Central Front office | queue.read/write by default | Facility-wide assignment, patient privacy still applies |
| Department Front office | queue.read/write by default | Assigned department and explicit patient access where required |
| Doctor | queue.read, emr.write | Own practitioner queue, active Doctor assignment and eligible scope |
| Nurse | queue.read by default | Assigned scope; no default ticket issuance |
| Ordinary staff | No implicit queue access | Active profile, module and appropriate explicit grants required |
| Patient portal | Own authenticated patient workflows | No staff queue management |
| Public QR visitor | Read-only secret-code endpoints | No login, throttled; no staff operations |

Actual effective grants may differ from defaults. Home department is a profile
attribute. Active, date-valid, unrevoked role assignments define operational
scope. A permission cannot borrow scope from another assignment. Patient
department grants are separately approved, expiring and revocable. Queue
issuance does not grant patient directory access. Restricted and merged
patients remain protected. Board management requires admin.write and queue
module access. Doctor transitions require emr.write plus practitioner
ownership. RBAC synchronization preserves customized grants.

## API reference

Prefix all paths with `/api/v1/queue/`. Staff endpoints require JWT,
`X-Facility-Code` and, for explicit department context, `X-Department-Code`.
The server validates the context and module. Facility-wide grants can omit the
department header. Public endpoints require no JWT.

| Method and path | Permission | Purpose |
| --- | --- | --- |
| GET dashboard-summary/ | queue.read | Scoped counts; optional date |
| GET walk-in/discovery/ | queue.read | Eligible departments and practitioners |
| GET walk-in/next-session/ | queue.read | practitioner_id, optional department_id |
| GET walk-in/tickets/ | queue.read | date, practitioner_id, status, patient_q |
| POST walk-in/tickets/ | queue.write | Issue ticket |
| GET walk-in/tickets/{id}/ | queue.read | Scoped detail |
| GET walk-in/tickets/filter-options/ | queue.read | Historical filter choices |
| POST walk-in/tickets/{id}/check-in/ | queue.write | Mark arrival |
| POST walk-in/tickets/{id}/cancel/ | queue.write | Mandatory reason |
| GET walk-in/tickets/{id}/print/ | queue.read | Printable slip data |
| GET doctor/today/ | emr.write | Own queue |
| POST doctor/call-next/ | emr.write | Call next eligible ticket |
| POST doctor/tickets/{id}/{action}/ | emr.write | start, complete or send-back |
| GET boards/ and boards/{id}/ | admin.write | Scoped board management |
| POST boards/ | admin.write | Create board |
| PATCH boards/{id}/ | admin.write | Rename or change active state |
| POST boards/{id}/new-code/ | admin.write | Rotate public code |
| GET board/{code}/ | Public | Read-only board, 120/min per IP |
| GET ticket/{code}/ | Public | Read-only ticket, 60/min per IP |

Examples use placeholders, never real credentials or patient identifiers.

```json
{"patient_id":"00000000-0000-4000-8000-000000000001","practitioner_id":1,"department_id":2,"priority_reason":""}
```

A successful issue returns HTTP 201 with fields such as token, status,
session_date, room and public_code. The latter is a secret. A cancellation
body is `{"reason":"Synthetic test cancellation"}`. A board creation body is
`{"name":"Test hall","department_code":"TEST"}`. Board public output contains
board, facility, department, generated_at, refresh_seconds and doctors.
Validation errors return 400, scope failures 403, invisible objects 404 and
invalid lifecycle or booking conflicts 409. Public missing or disabled links
return 404, and throttles may return 429. Ticket lists are unpaginated and
filtered to a day; the audit workspace uses its separate cursor pagination.
The public responses use no-store caching. Shared cache infrastructure is
needed for consistent throttling across workers.

## Database and migrations

Queue migrations 0001–0004 introduce tickets, doctor queue fields, boards and
audit columns. Scheduling 0009 branches add session end and session type,
0010 adds booking requests and 0011 merges those branches. Inspect the actual
migration graph with showmigrations and migrate --plan before upgrading.
Foreign keys protect historical records. Board names are unique per department.
Audit events exclude raw public codes, credentials and patient narratives.

## Local development

From the repository root, start Docker Desktop and run

```sh
docker compose -f infrastructure/docker-compose.yml up -d
cd backend
source .venv/bin/activate
# Load your existing private environment using its documented path.
source "$HOME/.hms-otp-hms-db-env"
python manage.py shell -c 'from django.conf import settings; d=settings.DATABASES["default"]; print(d["NAME"], d["HOST"], d["PORT"])'
python manage.py showmigrations
python manage.py migrate --plan
```

Confirm the local target and backup before explicitly running
`python manage.py migrate` and `python manage.py sync_rbac`. Synchronization
preserves customized grants. Start Django with
`python manage.py runserver 127.0.0.1:8001`. In a second terminal run
`cd frontend && pnpm install --frozen-lockfile && pnpm dev --host 127.0.0.1 --port 5173 --strictPort`.

Use [local OTP setup](local-otp-development.md) and request a synthetic code
in the UI before running `python manage.py retrieve_local_otp --phone 9800000001`
in a terminal with the same private environment. Never share the output.
[Staff email setup](staff-onboarding-email.md) documents private SMTP and
local encrypted outbox settings. Use synthetic addresses for local tests.

Create a synthetic practitioner with an active Doctor assignment, create an
active department and a walk-in session in Doctor setup, and issue a ticket
from the walk-in desk with a scoped Front office account. Use a separate
doctor login to call, start and complete. Open the slip QR and create a board
with an authorized administrator. Never expose local services publicly.

For automated tests use a separate disposable local PostgreSQL database with
an authorized test role and the isolated OTP database naming convention.
Disable local delivery providers for the full suite. Follow [testing](testing.md)
for database setup and commands. Never point test runners at hms_db.

## Manual acceptance checklist

- [ ] Book a scheduled appointment and reject a duplicate walk-in for the same doctor/day.
- [ ] Issue a walk-in and check capacity, cutoff, token and date.
- [ ] Verify another department cannot issue or inspect protected tickets.
- [ ] Call, send back, start and complete as the assigned doctor.
- [ ] Check dashboard counts against scoped tickets.
- [ ] Open the matching public QR status without login.
- [ ] Create, rotate, disable and reopen a waiting-hall board.
- [ ] Inspect authorized audit history and verify redaction.
- [ ] Inspect desktop and narrow layouts.
- [ ] Print preview and physical ticket acceptance remain pending.

For printing, open a synthetic ticket slip and choose Print ticket. Inspect
preview for paper size, margins, clipping and blank pages. Confirm token,
doctor, room, session date and time are readable. Print on the intended test
printer and scan the QR with a device that can reach the configured frontend
origin. Record the printer, paper size and outcome before marking passed.
C1I5 attempted printing but did not establish a verifiable preview or physical
output. Other checklist items have automated or synthetic browser coverage
as detailed in C1I5, not universal manual sign-off.

## C3A clinical handover

A future encounter should reference the immutable patient UUID, display UHID,
practitioner, facility and department, and exactly one originating appointment
or walk-in ticket. Serialize encounter creation on the source and enforce
source uniqueness. Preserve historical rescheduled records. Both sources have
consultation start and completion states. Reuse existing patient authorization
and SecurityAuditEvent infrastructure. Define clinical ownership, consent,
encounter closure and handover separately. No clinical encounter model or
endpoint exists in this phase. Do not change queue completion semantics.

## Limitations and release boundary

Physical printing is unverified. Portal OTP, future check-in, no-show and some
role variants were verified automatically rather than in the browser.
Live network fault injection remains incomplete. Production payment, trusted
SMS, email infrastructure, deployment hardening and external tamper-evident
audit storage require separate work. Local development readiness does not
constitute production acceptance.

## Git handover

Review the complete working tree before any future commit. Suggested groups
are queue authorization and integrity services with tests, scheduling and
identity integration, frontend queue and workspace integration with tests,
and documentation, generated references and PDFs. Review migration
dependencies together with their owning code. Include the pnpm lockfile when
it changes. Exclude private .env files, database dumps, logs, virtual
environments, node_modules, caches and secret links. Review synthetic
screenshots before including evidence. No staging or commits are authorized
in this phase.

### Review groups

1. Queue and visit integrity — `backend/apps/queue/` including authorization,
   services, selectors, views, tests and existing migrations; related scheduling
   services, booking intents, selectors and tests.
2. Scoped administration — identity access, delegation, RBAC catalog and views,
   patient merge integration, and their regression tests. Review existing
   permission changes alongside the owning feature before approval.
3. User interface — queue pages, dashboard selector and panel, shared context,
   scheduling and administration integration, styles and frontend tests.
   Review the lockfile if dependency changes are included.
4. Documentation — root README, developer guides, phase reports, reviewed
   synthetic evidence, references and regenerated PDFs. Regenerate references
   from the matching application revision before release.

The repository root also contains `hms_db_pre_uuid.dump` and
`hms_uuid_populated.dump`. Do not stage these database dumps. Check ignored
files and tracked changes separately before staging; private environment files,
local outboxes and generated logs must remain outside the commit.
