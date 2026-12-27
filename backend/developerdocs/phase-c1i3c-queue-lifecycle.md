# Phase C1I3C — Queue lifecycle integration

## Findings and corrections

Schedule, facility and department lifecycle dependency previews omitted unresolved
walk-in tickets. Patient merge dependency inspection also omitted them. Doctor
queue mutations relied on earlier authorization and could outlive a role or
account change. Queue Admin exposed more identifying and operational fields
than needed. These paths now use current authorization and dependency checks.

## Lifecycle matrix

| Operation | Issued, waiting, called, in consultation | Historical tickets |
| --- | --- | --- |
| Schedule deactivation | Block | Preserve |
| Facility or department deactivation | Block | Preserve |
| Staff departure | Block when associated practitioner has unresolved tickets | Preserve |
| Security suspension and session revocation | Allow; unresolved work remains for authorized review | Preserve |
| Patient merge | Block on either patient | Preserve original references |

Restoration retains existing rules and manually blocked slots. Ticket status
and identity participate in signed lifecycle previews so a changed dependency
invalidates the confirmation. Existing session dates and deadlines remain
unchanged. No automatic cancellation, reassignment or handover is performed.

## Authorization and concurrency

Queue operations reuse HMS scoped permissions, active staff and facility
module checks. Doctor actions recheck current practitioner ownership, role,
permission and patient privacy inside the transaction. Facility-wide grants
remain distinct from department grants. Mutations use the shared practitioner
and patient locking protocol and shared locks on applicable authorization
records. Merge inspection locks ticket dependencies and fails closed on
conflicting changes. Existing consultation completion remains available to the
authorized practitioner when the original schedule is no longer active.

Queue Admin remains read-only and scoped. Sensitive public codes and payment
references are excluded, patient display is minimized, and history access is
disabled. Public ticket and QR behavior is outside this phase.

## Operational limits

Suspension must remain available during an incident even with active tickets.
Authorized operations staff must review affected work. Automated cancellation,
reassignment and consultation handover require a separate policy decision.
Database administrators with direct SQL access remain outside application
authorization controls.

## Verification and migration

Focused tests cover unresolved and historical tickets, stale confirmations,
scoped authorization, suspension, merge conflicts, Admin privacy and concurrent
issuance. The focused C1I3A–C1I3C PostgreSQL run passed 29 tests, including
the new concurrency cases. The full backend suite passed 777 tests on a
disposable PostgreSQL database. The separate queue, scheduling, patient, portal
and identity run passed 721 tests. Frontend tests passed 77 tests, and lint,
TypeScript and production build passed. Django checks, migration drift,
strict OpenAPI validation, Python compilation and git diff checks passed.
No schema migration or permission catalog change is required.

## Files changed in this phase

Queue authorization, services, selectors, views, Admin, serializer type
annotations and tests were updated under `backend/apps/queue/`. Scheduling
and identity lifecycle services and patient merge services now include queue
dependencies. The OpenAPI enum configuration was updated for strict schema
validation. Existing lifecycle dialogs already render dependency and blocker
strings, so no additional frontend component changes were needed.

The working tree also contains earlier C1I3A and C1I3B changes. No permissions,
migrations, public QR behavior or clinical workflows were added in C1I3C.
