# B3N8 final integration and local development readiness

## Decision

The current source passed the regression and isolated local smoke checks below.
This establishes local development readiness within the tested scope. It does
not establish production readiness. The initial verification used disposable
databases. The later local integration follow-up inspected hms_db and an
approved provisioning operation created the records described below.

B3N7 is closed as an approved assessment. Manual permanent deletion remains
disabled for all business models. See [eligibility](hard-delete-eligibility.md).

## Verification

| Check | Result |
| --- | --- |
| Full Django regression | 632/632 passed |
| Frontend tests | 73/73 passed |
| TypeScript, Vite build, ESLint | Passed |
| Django system checks | Passed |
| Migration drift | No changes detected |
| Fresh PostgreSQL migration | Passed |
| Upgrade rehearsal | Passed, synthetic category preserved |
| Strict OpenAPI validation | Passed |
| Python compilation | Passed |
| git diff --check | Passed |

Tests ran on a separately initialized PostgreSQL instance bound to loopback.
The upgrade rehearsal used a separate database with the patient access
migration pending. The instance and synthetic web servers were stopped after
verification. No connection to hms_db was made.

## Synthetic browser smoke

A facility administrator signed in and opened the department access,
patient directory, doctor setup and appointment workspaces. The directory
showed the synthetic patient and doctor setup showed the generated session.
The empty appointment list rendered correctly. This was a smoke test; the
full role and lifecycle browser walkthrough remains documented in
[B3N6 acceptance](phase-b3n6-frontend-acceptance.md).

## Local startup

Follow [setup](setup.md) and [environment](environment.md). Confirm the target
database and take an appropriate backup before applying any existing
migrations to an established local installation. Review custom role grants
before running RBAC synchronization. The initial verification did not apply either action to
hms_db.

For a configured local installation, start PostgreSQL through Compose, run
Django on 127.0.0.1:8001 and Vite on 127.0.0.1:5173. Configure local OTP
only as described in [local OTP](local-otp-development.md). Keep all keys and
outboxes private. The local provider is unsuitable for production.

## Remaining limitations

The real SMS and payment integrations, production infrastructure and external
tamper-resistant audit storage require separate work. The application audit
store has application-level protections. No manual hard-delete policy or
patient merge reversal is available. The initial test run did not validate existing local data. The later read-only
inspection verified migration state and the Hospital administrator catalog.

## Local integration follow-up

The frontend follow-up passed 76 of 76 tests and the full backend suite passed
632 of 632 on disposable PostgreSQL. Build, TypeScript, lint, Django checks,
migration drift, Python compilation and git diff checks passed. The earlier
73-test frontend result above belongs to the initial run.

The synthetic browser walkthrough verified authorized Department Access,
Block and Unblock, and rejection of a superuser without a staff profile.
The slots dialog uses server-returned actions, responsive scrolling and a
visible close control. The facility-wide request context is used for eligible
facility managers. Denied, loading and service-error states are distinct.

## Local administrator provisioning

The read-only inspection found no pending migrations in the local database.
The Hospital administrator role matched its default grants, with no
customization marker. This establishes the synchronized catalog state.
The inspection did not independently establish when sync_rbac last ran.

The approved local operation linked the existing hospitalmanager user to
active StaffProfile SYS-HM-A01 in A01, with no department and designation
Hospital administrator. It created a facility-wide Hospital administrator
assignment valid from the local date of provisioning, with no end date.
The user identity, credential, email and Django flags remained unchanged.

The initial association used a reviewed transaction and the shared audit
writer. The existing role-assignment service created the assignment and
recorded its own audit event. The transaction verified the unchanged user and
role grants. One profile, one assignment and two audit events were created.
The normal invitation workflow creates a new user and cannot link an existing
one. Follow the separately authorized procedure in [security](security.md) for
any future provisioning. This development example is not a production default.

Read-only local checks confirmed the active assignment, schedule authorization
for nine schedules and Block eligibility for 216 future slots. Unblock
eligibility was checked on an in-memory blocked copy of a slot. Correction,
history and portal scope checks passed, as did explicit department grant and
revoke checks. Self-approval was rejected. No local patient or schedule was
mutated by these checks. The role has no explicit consent-management or
assisted-recovery grant. Existing superuser permission resolution can still
supply implicit permissions where a service uses it. No custom grants were added.

## Local acceptance checklist

- [ ] Confirm Docker PostgreSQL and the intended local database target.
- [ ] Review migration plan and customized role grants before any write.
- [ ] Start backend and frontend on loopback and sign in to the intended facility.
- [ ] Confirm the active staff profile and current facility-wide assignment.
- [ ] Open generated slots and review eligible actions and dependency blockers.
- [ ] Check Department Access loading and authorization states.
- [ ] Verify independent approval with a different authorized account.
- [ ] Test corrections and portal lifecycle only with approved synthetic records.
- [ ] Confirm local OTP and staff email delivery using private test outboxes.
- [ ] Keep production SMS, payment evidence and deployment review separate.

The browser smoke used synthetic accounts. The local authorization checks
were read-only. A complete manual acceptance walkthrough on the local
development data remains an operator task.
