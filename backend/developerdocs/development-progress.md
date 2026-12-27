# Development progress

| Phase | Status and scope |
|---|---|
| B2B1–B2B6 | Django Admin security hardening for tokens, RBAC, patients, scheduling, core, identity and portal |
| B3A–B3I | Authorization delegation, authentication lifecycle, patient portal ownership, scheduling and integration hardening |
| B3J | Opt-in local OTP delivery with encrypted private outbox |
| B3K | Explicit synthetic provenance for authorized local development database use |
| B3L | Staff invitation, email delivery, assisted password reset and automatic sign-in after setup |
| B3M | Documentation consolidation and PDF regeneration |
| C1 | In development by another team member on a separate branch |
| C2A and later | Pending |

## Verification evidence

The B3M request reports 506 backend tests and 53 frontend tests passing, with
TypeScript build, lint, Django checks, migration drift, OpenAPI validation and
Python compilation passing. These are prior reported results. See
[documentation audit](phase-b3m-documentation-audit.md) for checks actually
performed during B3M.

Gmail SMTP configuration and authentication were manually verified previously.
Actual invitation delivery and the complete browser recovery journey remain
unverified. Production readiness also requires approved SMS and payment
integrations, operational scheduling, shared throttling, protected backups,
independent audit protection and deployment review.

## Phase B3N2

Facility, department and staff lifecycle actions reuse scoped authorization,
dependency previews, single-use confirmations and security audit events.
The staff suspended status adds an identity migration. No hard deletion,
employment reinstatement, queue or schedule retirement features are included.
See [record lifecycle](record-lifecycle.md) for policy and limitations.

## Phase B3N3

Schedule and manual slot lifecycle management uses scoped permissions,
dependency previews, single-use confirmations and security audit events.
Identity migration 0013 widens the permission action field. Existing appointment
history and manual blocks remain preserved. See [record lifecycle](record-lifecycle.md)
and [scheduling security](scheduling-security.md).

## B3N4A — Patient portal and consent lifecycle

Implemented scoped portal suspension and restoration, append-only consent
management, session revocation and shared lifecycle confirmations. Verification
results are recorded with the phase completion report.

## B3N4B

Implemented scoped patient correction, versioned encrypted history, contact
reverification and permission-aware profile controls. See record-lifecycle.md
for the authorization matrix and patient-portal-otp.md for ownership rules.

## B3N5B

Implemented registration/deactivation serialization and facility-wide portal
management context. The approved default Hospital administrator grant adds
registration write. Customized role grants remain preserved. Verification
results and open policy proposals are recorded in the B3N5 integration audit
and patient-authorization documentation.

## B3N5C department access

Implemented explicit request, independent approval, renewal and revocation
with protected history and scoped authorization. Verification is recorded in
the phase report and test suite. No queue or Phase C1 changes.

## B3N6 frontend lifecycle integration

Reviewed lifecycle navigation, authorization context and confirmation handling.
Verification and browser coverage limitations are recorded in
[B3N6 acceptance](phase-b3n6-frontend-acceptance.md).

## B3N7 approved policy assessment

Manual hard deletion is deferred for all current business models. See
[the eligibility matrix](hard-delete-eligibility.md). No new deletion policy,
permission or schema change was introduced.

## B3N8 local readiness

Full regression and isolated migration rehearsals passed. See the
[B3N8 readiness report](phase-b3n8-local-readiness.md) for results, smoke-test
coverage and limitations. Initial verification did not modify the development database.
The approved local provisioning follow-up is recorded in the readiness report.

## B3N8 final documentation and local provisioning

The integration follow-up passed 632 backend and 76 frontend tests. The
synthetic browser check verified authorized Block/Unblock and Department
Access, plus denial for a superuser without staff. Read-only local checks
verified the newly provisioned A01 administrator and audit records.
[B3N8 readiness](phase-b3n8-local-readiness.md) distinguishes these checks
from manual acceptance and documents remaining limitations. B3N7 hard
deletion and patient merge reversal remain deferred. Production integrations
and future modules remain separate.


## B3N9 RBAC workspace

Separated role editing, global permission history and facility security
events into independently routed pages. Added scoped cursor APIs,
validated filters and PostgreSQL ordering indexes. Existing role grants and
audit records are preserved. See [security](security.md) and
[API reference](api-reference.md) for the contracts.

Verification on disposable PostgreSQL passed 636 backend tests and 76 frontend
tests. The final focused audit suite passed four tests after the search window
default was added. TypeScript, Vite build, ESLint, Django checks, migration
drift, strict OpenAPI validation, Python compilation and Git diff checks passed.
Synthetic browser sessions verified facility event access, denial of global
history for a facility administrator, and system administrator history access.
The index migrations were exercised on the disposable instance only.

## C1I3D scope alignment

Phase C1I3D aligns operational assignment scope and workflow-specific department discovery. See phase-c1i3d-scope-alignment.md for policy, verification and local synchronization guidance.


## C1I3E queue dashboard

Phase C1I3E adds permission-aware queue dashboard aggregates and responsive workspace integration. See [verification and permission matrix](phase-c1i3e-queue-dashboard-alignment.md).


## C1I4A public queue

C1I4A corrects public ticket routing and verifies public board integration. See [C1I4A](phase-c1i4a-public-queue-integration.md).


## C1I4B queue audit

C1I4B completed transactional queue audit coverage and verified the existing Security events workspace. See [verification](phase-c1i4b-transactional-audit.md).


## C1I5 acceptance

See [queue integration acceptance](phase-c1i5-integration-acceptance.md) for the final test matrix, evidence and printing checklist.


## C1I6 documentation freeze

C1I5 recorded 805 backend, 307 queue/scheduling and 79 frontend tests passing. C1I6 consolidates documentation. Physical printing remains unverified. See [C1I6 queue handover](phase-c1i6-queue-handover.md).
