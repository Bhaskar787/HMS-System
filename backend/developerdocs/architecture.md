# System architecture

## Runtime and boundaries

HMS is a modular monolith. One Django and Django REST Framework application serves
versioned JSON APIs over PostgreSQL. React and TypeScript run in a separate Vite
browser client. The Django apps share a process and database, with domain ownership
in core, identity, patients, scheduling and portal. Infrastructure Compose starts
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
The stakeholder architecture report describes a wider target system. Full EMR, laboratory, pharmacy, billing and external interoperability
remain future work on this branch. Catalog entries alone do not implement them.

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

The current permission resolver synthesizes catalog permissions for active
superusers, subject to module and account checks. Sensitive operational services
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
