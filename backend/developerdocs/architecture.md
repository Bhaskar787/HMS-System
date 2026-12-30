# System architecture

## Runtime and boundaries

HMS is a modular monolith. One Django and Django REST Framework application serves
versioned JSON APIs over PostgreSQL. React and TypeScript run in a separate Vite
browser client. The Django apps share a process and database, with domain ownership
in core, identity, patients, scheduling, queue, portal and laboratory. Infrastructure Compose starts
PostgreSQL only. The development web processes run separately.

[System architecture diagram](diagrams/system-architecture.mmd)

:::figure architecture

## Request lifecycle

The URL resolver dispatches to a view. DRF authenticates the caller and applies
permissions and throttles. HMS helpers resolve the facility and, where applicable,
department and practitioner scope. Serializers validate input. Services own
transactional changes and selectors encapsulate scoped reads. Database constraints
and locks reinforce the business rules. Responses are shaped by serializers.
Security events record selected actions through the shared audit writer.

## App ownership

| App | Responsibilities |
|---|---|
| core | Facilities, departments, geography, module flags, number series, security audit events and job wrapper |
| identity | Users, staff and practitioner profiles, scoped role assignments, JWT sessions, onboarding and email delivery |
| patients | UUID and UHID identity, demographics, contacts, identifiers, consent, registration and privacy-aware search |
| scheduling | Weekly sessions, slots, appointment transitions, booking idempotency and maintenance commands |
| portal | Patient account ownership, OTP challenges, assisted verification, synthetic provenance and patient-facing APIs |

## Authentication and authorization

Staff use password login or a one-time invitation followed by password setup.
The portal uses mobile OTP. JWTs carry an audience kind and session version.
Protected requests and refresh validate current account eligibility and version.
Facility and department role assignments have validity dates and revocation
state. Module switches and effective grants determine access. See
[security](security.md) and the [default role matrix](reference/default-role-permissions.md).

## Integrations and operations

Staff email can use SMTP or an explicitly local encrypted outbox. Patient SMS
uses a provider interface, with an opt-in local test provider included. No real
SMS or payment gateway is bundled. Scheduled jobs need an external scheduler.
The stakeholder architecture report describes a wider target system. EMR, clinical laboratory operations, pharmacy, billing and external interoperability remain future work on this branch.

## Patient identity and merge boundary

The patient module owns duplicate review and the two-person merge service.
The source and canonical patient rows are locked in UUID order. The existing
lifecycle confirmation service binds the review to a dependency fingerprint,
actor and scope. Scheduling locks and rechecks the patient before booking.
Clinical, consent and correction foreign keys remain attached to their original
patient. See [record lifecycle](record-lifecycle.md) for the approved policy.

## B3N5C explicit patient department access

Facility-level patient identities use a separate request and grant history.
Shared selectors enforce live grants alongside operation permissions. Services
use scoped locks, independent approval and the existing lifecycle confirmation
and audit mechanisms. See patient-authorization.md.

## System and operational administrator boundaries

Django `is_superuser` identifies a global system administrator. Django
`is_staff` permits entry to Django Admin subject to model and HMS controls.
An HMS StaffProfile links the existing user to one facility and records
employment status and an optional home department. RoleAssignment supplies
facility scope, an optional department and validity dates.

The current permission resolver synthesizes only global admin permissions for active superusers. Sensitive operational services
also check active staff and, for example, explicit role grants for schedule
lifecycle, merge and department access approval. A superuser flag cannot replace
these checks. See [security](security.md) for provisioning and
[B3N8 readiness](phase-b3n8-local-readiness.md) for local evidence.

## C1I3D scope alignment

Staff home department is a profile attribute. Operational scope is derived from role assignments, patient access from the patient authorization policy, and discovery from workflow-specific records. See phase-c1i3d-scope-alignment.md.


## C1I3E queue dashboard

The staff dashboard uses the queue summary selector for scoped walk-in aggregates, independently of scheduled appointment statistics. See [C1I3E](phase-c1i3e-queue-dashboard-alignment.md).


## C1I4B queue audit

Queue services use the centralized SecurityAuditEvent infrastructure. Transaction and lock boundaries are documented in [C1I4B](phase-c1i4b-transactional-audit.md).


## C1I5 acceptance

See [queue integration acceptance](phase-c1i5-integration-acceptance.md) for the final test matrix, evidence and printing checklist.


## Queue development freeze

The queue is implemented as a separate module integrated with scheduling and patient identity. Clinical encounters remain future work. See [C1I6 queue handover](phase-c1i6-queue-handover.md).


## C4A2 laboratory catalogue

The catalogue uses the existing facility module, active staff assignments and
PostgreSQL. Test definitions have separate editable drafts and immutable
published versions. Category, unit and test codes are facility-scoped.
Versioned definitions pin their category, performing department, parameters,
specimen requirements and reference configuration. Flat panels pin individual
published test versions. The readiness response separates module enablement,
effective approved catalogue presence and facility operational approval.
Clinical operation availability is false throughout C4A2. See the
[C4A2 implementation and verification](phase-c4a2-laboratory-catalogue.md).


## C4A3A laboratory order foundation

The laboratory domain owns synthetic standalone orders and their pinned
catalogue lines. It issues facility-scoped non-resetting accessions through
the existing number allocator. Staff JWT, explicit scoped grants, current
patient visibility and provenance, and a verified isolated database govern
this development workflow. Clinical laboratory readiness remains disabled.
Encounter references are opaque pending the EMR contract. Financial eligibility
will come from Billing. See [C4A3A implementation](phase-c4a3a-laboratory-orders.md).

## C4A3B synthetic specimen boundary

The laboratory domain derives collection tasks from pinned order requirements. A scoped collector records an immutable physical identifier, assignments and collection history in one transaction. Explicitly configured sharing groups govern multi-test assignments. The isolated synthetic path includes labels and keeps clinical readiness disabled. See [C4A3B design and verification](phase-c4a3b-specimen-collection.md).


## C4A3C specimen disposition

The synthetic receiving domain records receipt, assessment and terminal specimen history. Required current accepted assignments determine test readiness. Recollection links a replacement slot to its historical attempt. Clinical operation remains disabled. See [C4A3C](phase-c4a3c-specimen-disposition.md).

## C4A4A manual laboratory bench entry

The performing-lab bench uses existing order and specimen scope. Required current accepted assignments unlock work assignment and result entry. Each numbered result pins the ordered version and specimen baseline, and submission seals the current observation generation. The specimen invalidation transaction makes dependent results ineligible while retaining observations and provenance.

[C4A4A result entry](phase-c4a4a-laboratory-result-entry.md)

## C4A4B independent laboratory review

Synthetic lab technologists and pathologists apply independent decisions to sealed result revisions in the performing laboratory. Review decisions drive the existing result lifecycle. An exact predecessor links every correction to preserved prior history. Clinical authorization and report release use separate boundaries.

[C4A4B laboratory result authorization](phase-c4a4b-laboratory-result-authorization.md)

## C4A4C synthetic critical communication

Critical assessment binds a verified observation to its approved pinned catalogue rule and specimen context. Synthetic delivery requires independent authorization of the same revision. The originating ordering clinician is the only eligible recipient. The communication history stays separate from treatment and report release.

[C4A4C critical result communication](phase-c4a4c-critical-result-communication.md)

## C4A5A internal laboratory reports

Complete current authorized results are sealed in synthetic manifests. Private artifacts are rendered from the snapshot outside the order lock, then revalidated before availability. Preparation, internal review, issuance and disclosure use separate action boundaries.

[C4A5A report foundation](phase-c4a5a-laboratory-report-foundation.md)

## C4A5B synthetic report lifecycle

The report publication ledger records exact-version issuance, disclosure clearance, amendment registration and withdrawal. The current issue is projected from immutable decisions and current source eligibility. C4A5B provides staff decisions only.

[C4A5B report lifecycle](phase-c4a5b-report-lifecycle.md)

## Laboratory staff workspace

The laboratory workspace shares Carepoint staff authentication, facility selection and operational department context. Each laboratory route is loaded independently. Staff use existing versioned LIS contracts and the patient portal uses its separate patient OTP audience.

## Synthetic analyzer transport

C4A6A adds a dedicated machine input that resolves its scope from the registered device, not from the request. Approved interface profiles are immutable and revisions require an independent Pathologist. A receipt and its validation history are isolated from the clinical result pipeline. See [C4A6A analyzer foundation](phase-c4a6a-analyzer-foundation.md).

## Analyzer mapping and controlled import

An immutable profile owns exact published parameter mappings. Staff validation matches current accepted specimens and separates transport receipt from clinical readiness. Controlled import retains existing result verification and authorization.

## C4A7C clinical laboratory boundary

The existing EMR encounter links to synthetic LIS orders through a nullable
protected foreign key. See [C4A7C integration](phase-c4a7c-emr-lis-integration.md)
for treatment authorization, report release and lifecycle boundaries.


## C4A7D integration acceptance

The authoritative EMR encounter links to synthetic LIS orders through a nullable protected foreign key. The requesting clinic and performing laboratory may differ. See [final acceptance](phase-c4a7d-final-integration-acceptance.md) and [integration contract](phase-c4a7c-emr-lis-integration.md).
