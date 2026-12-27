# C1I3D frontend browser acceptance

## Environment

Acceptance used the actual Django server and Vite React application on
loopback, with separate Chrome browser contexts for each synthetic account.
The backend used a newly migrated, explicitly named disposable PostgreSQL
database. Automated suites used separate disposable PostgreSQL test databases.
The portal used the local encrypted OTP outbox and private terminal retrieval.
Email used the in-memory backend. No external SMS, email or payment was sent.
The normal development database was not used.

The synthetic facilities contained General Medicine, Cardiology, Orthopaedics,
Radiology, an inactive department and a historical-only department. Fixtures
included future appointment slots, walk-in sessions, a department without a
practitioner, completed appointment history and a second facility with the
queue module disabled. A ticket was issued using the service's prior-day
fixture clock and checked in through the UI on its actual session date.

## Role coverage

| Synthetic account | Scope and relevant access |
| --- | --- |
| System Super Admin | System authority plus explicit facility-wide Hospital administrator assignment |
| Hospital administrator | Facility-wide operational grants, including queue read and board administration |
| Read-only queue administrator | Custom role with queue.read only |
| Central Front office | Facility-wide registration, appointment and queue permissions |
| Department Front office | General Medicine assignment with the same default role |
| Department administrator | Hospital administrator assignment limited to General Medicine |
| Doctor | Active Doctor assignment and practitioner profile; separate second doctor for queue tests |
| Nurse | Default Nurse permissions, including queue read |
| Ordinary staff | Active staff profile without queue grants |
| Patient | Registered through the portal with a synthetic mobile and OTP |

Home department does not narrow a facility-wide assignment. The existing
customized RBAC synchronization behavior and independent patient-access
approval remain in force.

## Browser results

| Scenario | Expected and observed |
| --- | --- |
| System and facility administration | Authorized dashboard and workspace navigation visible; facility switching cleared the previous department and disabled queue issuance in the second facility |
| Central Front office | Synthetic registration and profile, appointment booking, rescheduling and cancellation completed |
| Walk-in desk | Discovered a session, issued a token, opened the print slip, checked in a prior-day-issued ticket on its valid date and cancelled an eligible ticket |
| Scoped Front office | Only assigned department appeared; cross-department issuance and unauthorized facility requests were denied |
| Doctor | Called a patient, sent the patient back, called again, started and completed a consultation; another practitioner's mutation and a second active consultation were denied |
| Read-only and unauthorized staff | Read-only queue displayed without issuance controls; direct mutation denied; nurse board navigation denied |
| Boards | Created a board, opened its public display without patient identifiers, rotated the link and disabled the board; old and disabled links were rejected |
| Department access | A requester submitted a reauthenticated request and a different facility administrator approved it; cross-department board mutation returned 404 |
| Patient portal | Registered and verified synthetic accounts with OTP, signed in, viewed own history and cancelled a staff-booked appointment. A second account completed the explicitly enabled isolated demo confirmation and cancellation flow |
| Responsive UI | Desktop dashboard and access page rendered; mobile walk-in page checked at 390px and 320px after the correction below |
| Session lifecycle | Expired access token refreshed and staff logout cleared local tokens |

Browser checks used the real UI for the listed workflows. Direct authorization
probes were authenticated HTTP requests made from separate browser contexts.
The automated suites additionally cover concurrency, practitioner ownership,
active-consultation limits, lifecycle dependencies and session boundaries.
Browser checks do not establish every possible permission combination.

## Confirmed defect and correction

At 390px, the top bar and walk-in filter grid overflowed the viewport to
602px. Responsive rules in `frontend/src/App.css` and
`frontend/src/features/queue/queue.css` now hide the redundant mobile
breadcrumb, constrain header controls and stack the filters. Chrome measured
390px document width and 390px scroll width after the fix. The 320px check
also had no horizontal document overflow. No authorization
or queue business rules changed.

## Evidence

Screenshots are in [evidence/c1i3d](evidence/c1i3d/). They contain synthetic
data only. Examples include the [desktop dashboard](evidence/c1i3d/desktop-system-dashboard.png),
[department access](evidence/c1i3d/desktop-department-access.png),
[walk-in issue](evidence/c1i3d/walk-in-issued.png),
[public board](evidence/c1i3d/public-board.png),
[portal history](evidence/c1i3d/portal-history.png) and
[mobile layout](evidence/c1i3d/mobile-walk-in.png).

## Automated verification

| Check | Result |
| --- | --- |
| Full backend suite | 785 passed |
| Focused queue and scheduling suites | 287 passed |
| Frontend suite | 78 passed |
| TypeScript, frontend build and lint | Passed |
| Django system check | Passed |
| Migration drift | No changes detected |
| Fresh disposable browser database migrations | Passed |
| Strict OpenAPI validation | Passed |
| Python compilation and git diff --check | Passed |

The previous reported baseline was 781 backend and 78 frontend tests. Current
discovery found four additional backend tests. This phase introduced no
migrations. Existing migration files remain part of the working tree.

## Local readiness and limitations

Use the normal documented local setup and synchronize RBAC only under the
approved local procedure. Customized grants are preserved and may require
separate review. Operational permissions still require active staff, valid
assignments and enabled modules. Refresh the session after role changes.
No permission synchronization or migration was applied to `hms_db` here.

The browser check-in used a synthetic prior-day-issued fixture instead of
waiting overnight. Exhaustive concurrency and maximum-active-consultation
checks were automated backend tests. The named
`HMS_Walk_in_Queue_Design.md` was not found in the working tree; the existing
C1I3A–D documentation and implemented policies were used. No public QR changes
or subsequent phase work were undertaken.

The disposable browser database, temporary credentials and local OTP outbox
were removed after verification. The final branch was `bhaskar`. Git reported
80 tracked changes and 34 untracked files with `--untracked-files=all`.
Existing working-tree changes were preserved. No commit or push was made.
