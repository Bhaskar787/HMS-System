# Phase C1I3D — Department, facility scope and RBAC alignment

## Findings

The staff home department was used as an operational restriction even for
facility-wide assignments. Permission resolution also treated superuser status
as a general operational grant. Scheduling and queue discovery used different
eligibility rules, while historical choices could disappear when future
sessions were unavailable.

Read-only inspection of local A01 found active departments B01, DEMO-CARD and
STAFFXRAY. The inspected A01 schedules were appointment sessions, with no
walk-in sessions. The active hospitalmanager profile has a facility-wide
Hospital administrator assignment. Its existing local grants include
admin.write, schedule lifecycle, patient correction, portal account management
and patient department access management. It lacked queue.read and queue.write
at inspection. Waiting-hall board management uses admin.write. Module switches,
record dependencies and independent approvals still apply.

The inspected Front office assignment was facility-wide despite a home
department. Its customized role lacked queue.read, queue.write and
appointments.write, while registration.read/write and appointments.read were
present. A revoked Nurse assignment remains history. No local grants or
assignments were changed. These findings describe the inspected snapshot.

## Approved permission matrix

| Operation | Required grant and boundary |
| --- | --- |
| Monitor walk-in tickets | queue.read, active staff and authorized scope |
| Issue or modify desk tickets | queue.write, authorized department and patient privacy |
| Manage waiting-hall boards | admin.write, authorized department |
| Doctor queue and consultation | emr.write, active Doctor role and practitioner ownership |
| Schedule lifecycle | appointments.manage_schedule_lifecycle or own-schedule grant with ownership |
| Patient corrections | Applicable registration correction grants, privacy and confirmation |
| Department access | Existing registration permissions and independent grant approval |
| Portal account management | portal.manage_account_status and lifecycle controls |
| Global system administration | System authority, separate from operational grants |

The default Hospital administrator role now includes queue.read. It does not
include queue.write. Front office defaults include queue.read/write and
appointments.write. Customized roles are preserved by synchronization.
Department-specific reception needs a department assignment with those grants;
central reception needs a facility-wide assignment.

## Scope and selection

Home department is profile information. Active, unrevoked, date-valid role
assignments determine operational scope. Facility-wide grants apply across
active departments in that facility. Department grants apply only to their
department. A permission cannot borrow the scope of an unrelated role.
Explicit context is validated on the server. The client clears previous
requests and reloads authorization when changing context.

Patient access remains independently governed by registration permissions,
restricted/merged patient policy and explicit department grants. Appointment
and queue permissions do not confer longitudinal patient access.

| Workflow | Department source |
| --- | --- |
| Administration and role delegation | Active departments within the administrative grant |
| Appointment history | Authorized appointment records, including inactive departments |
| Booking and rescheduling | Eligible future appointment slots and practitioner scope |
| Clinical setup | Authorized active departments with a matching Doctor assignment |
| Walk-in issuance | Eligible walk-in sessions with queue.write |
| Walk-in history | Authorized ticket records, independent of current sessions |
| Patient department access | Existing request, independent approval and revocation policy |
| Waiting-hall boards | Active departments within admin.write scope |

System superuser authority remains available for global administration.
Clinical and operational actions require their respective HMS grants and
ownership checks. Superuser status alone does not authorize clinical work.

## API and UI

- GET /api/v1/scheduling/appointments/filter-options/ returns authorized history choices.
- GET /api/v1/queue/walk-in/discovery/ returns eligible walk-in sessions and departments.
- GET /api/v1/queue/walk-in/tickets/filter-options/ returns historical ticket choices.
- GET /api/v1/clinical-setup/departments/ returns authorized clinical setup departments.
- The workspace department selector changes request context and refreshes access.
- My access remains visible only to system superusers.

## Verification

| Check | Result |
| --- | --- |
| Full backend PostgreSQL | 785/785 passed, four disposable worker clones |
| Frontend | 78/78 passed |
| Synthetic browser | Five account scenarios passed |
| TypeScript, Vite build, ESLint | Passed |
| Django checks, migration drift | Passed, no drift |
| Strict OpenAPI, Python compilation, git diff check | Passed |

Browser scenarios covered facility-wide and department-only Front office,
Hospital administrator, Doctor and system-only accounts. Browser data and
its disposable database were removed. No development database writes were made.

## Local synchronization

Review customized grants first. From the backend directory, activate the
virtual environment and source your private development environment. Run
`python manage.py sync_rbac` only when you intend to update the local catalog
and non-customized defaults. This command was not run against hms_db in this
phase. Review customized Front office grants separately and explicitly approve
any additions. Refresh the staff session after changes.

No migration is required for this policy change. No assignments were changed.
