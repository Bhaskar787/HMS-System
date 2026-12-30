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
| C4A1 | Laboratory architecture inspection and approval for catalogue foundation |
| C4A2 | Versioned laboratory catalogue, scoped publication, readiness boundary and PostgreSQL verification |
| C4A3A | Synthetic lab orders, accessions, scope and early cancellation |
| C4A3B | Synthetic specimen collection, assignment and label identification |
| C4A3C | Synthetic receiving, disposition, recollection and readiness |
| C4A4A | Synthetic worklist, assignment, typed observations and sealed submission |
| C4A4B | Independent synthetic verification, authorization and correction |
| C4A4C | Synthetic critical assessment, communication, acknowledgment and exception handling |
| C4A5A | Complete synthetic reports, sealed manifests and private PDF generation |
| C4A5B | Synthetic issuance, clearance, amendment and withdrawal |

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


## C4A2 laboratory catalogue

The laboratory app owns eight catalogue tables and a staff API for
versioned definitions, with clinical operations unavailable. The phase
includes disposable PostgreSQL migration rehearsals and synthetic catalogue
tests. See the [C4A2 implementation and verification record](phase-c4a2-laboratory-catalogue.md).


## C4A3A laboratory order and accession foundation

The synthetic order workflow supports exact catalogue selections, flat panel
expansion, facility accession allocation, scoped reads and early cancellation.
Migration and verification evidence is in the
[C4A3A completion record](phase-c4a3a-laboratory-orders.md). Specimen workflows
remain the scope of a separate phase.

## C4A3B synthetic specimens

Collection, slot assignment, opaque identifiers and scoped label issuance are available in isolated synthetic development. See [C4A3B verification](phase-c4a3b-specimen-collection.md).


## C4A3C specimen disposition

Synthetic receipt, disposition, custody history, recollection and derived specimen readiness are implemented. Bench testing and result entry are separate C4A4 decisions. See [C4A3C](phase-c4a3c-specimen-disposition.md).

## C4A4A laboratory bench entry

Synthetic worklist, assignment and result submission are implemented. Clinical independent verification is a later checkpoint. See [C4A4A](phase-c4a4a-laboratory-result-entry.md) for verification and pending approvals.

## C4A4B independent result review

The synthetic review and correction workflow is implemented. Critical result communication is a later checkpoint. See [C4A4B](phase-c4a4b-laboratory-result-authorization.md) for verification and open approvals.

## C4A4C critical result communication

The synthetic critical assessment and acknowledgment workflow is implemented. Report release and clinical activation remain separate. See [C4A4C](phase-c4a4c-critical-result-communication.md) for verification and approvals.

## C4A5A synthetic report foundation

Complete reports and private internal PDF generation are implemented. See [C4A5A](phase-c4a5a-laboratory-report-foundation.md) for evidence and approvals.

## C4A5B synthetic report lifecycle

Synthetic issue, separate clearance, amendment and withdrawal are implemented. See [C4A5B](phase-c4a5b-report-lifecycle.md) for verification and remaining approvals.

## C4A5C patient portal laboratory reports

The existing Carepoint portal reads current, issued and explicitly cleared synthetic reports through scoped list, detail and PDF operations. The new opt-in defaults off. See [implementation, verification and browser evidence](phase-c4a5c-patient-portal-reports.md).

## C4A5D laboratory staff frontend

The integrated Carepoint workspace connects catalogue, orders, specimen workflows, results, critical communication and report lifecycle to the existing APIs. Verification and screenshots are recorded in [C4A5D acceptance](phase-c4a5d-laboratory-workspace-acceptance.md).

## C4A6A analyzer foundation

Dedicated device credentials, independent profile approval and a durable synthetic inbox are implemented. Device matching, parameter mapping, clinical import and protocol adapters remain outside this phase. See the [C4A6A checkpoint](phase-c4a6a-analyzer-foundation.md).

## C4A6B analyzer import

Exact profile mappings, the scoped Carepoint inbox, immutable review history and deliberate working-result import are implemented. See the [C4A6B checkpoint](phase-c4a6b-analyzer-result-import.md).

## C4A6C synthetic analyzer simulator and acceptance

The loopback-only `simulate_analyzer` command, completed Carepoint analyzer device/inbox workspace and consolidated developer docs/PDFs are documented. See [C4A6C acceptance](phase-c4a6c-analyzer-integration-acceptance.md) for executed checks and pending host verification.


## C4A7D final acceptance

The final regression and local read-only migration findings are recorded in [C4A7D](phase-c4a7d-final-integration-acceptance.md). Real clinical operations and billing remain deferred.
