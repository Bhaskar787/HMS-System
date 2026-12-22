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
The stakeholder architecture report describes a wider target system. Queue
management, full EMR, laboratory, pharmacy, billing and external interoperability
remain future work on this branch. Catalog entries alone do not implement them.
