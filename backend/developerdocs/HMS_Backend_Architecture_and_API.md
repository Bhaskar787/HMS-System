# HMS Backend Architecture and API

## Reading the implementation

The current API is a Django REST Framework modular monolith backed by PostgreSQL.
The browser is a separate React and TypeScript client. See the
[architecture](architecture.md), [database guide](database-guide.md),
[security](security.md) and [scheduling lifecycle](scheduling-security.md).

:::figure architecture

## API contract

The versioned API is under /api/v1/. The live schema is at /api/schema/ and
Swagger at /api/docs/. The [generated OpenAPI contract](reference/openapi.json)
and [operation index](reference/api-operations.md) describe the current
implementation. The [API guide](api-reference.md) explains authentication,
scope, errors and example payloads.

## Boundaries and data

The apps own core configuration, identity, patient records, scheduling,
portal and walk-in queue workflows, and the versioned laboratory catalogue. Cross-app foreign keys are real PostgreSQL relationships.
Services enforce mutations and transaction boundaries. Selectors and permissions
restrict reads. Module switches do not imply that every catalogued module has
a working API.

:::figure database

## Security and lifecycle

Staff and patient JWT audiences are checked separately with session versions.
Role grants are scoped to facilities and optionally departments. System
superusers control global role definitions and privileged delegation. Patient
portal access is bound to verified ownership and the configured facility.
Django Admin has additional read-only and scope protections.

:::figure lifecycle

## Deployment limitations

The local Compose file provisions PostgreSQL only. Real SMS, payment evidence,
recurring job orchestration, production monitoring, independent tamper-evident
audit storage and comprehensive clinical modules require further work.
SMTP delivery is synchronous after commit. Configure trusted HTTPS URLs,
secrets, transport and a recovery plan before deployment.

### B3N4C implementation note

Patient duplicate management uses explicit facility-scoped authorization and
independent password-reauthenticated approval. The source identity is retained
as a merged record, with historical references preserved. Portal account
transfer and executable merge reversal are deferred. See
[record lifecycle](record-lifecycle.md) for the current policy and constraints.

### B3N8 operational authorization

Django system superusers retain global administration. HMS operational
lifecycle services additionally require active facility staff and, where
specified, explicit current role grants. Django `is_staff` controls access to
Django Admin and does not create an HMS StaffProfile. The local provisioning
example and verification boundaries are in [B3N8 readiness](phase-b3n8-local-readiness.md).
The slot dialog uses facility-wide context only for eligible facility managers.
Department access remains independently approved. See [security](security.md)
and [patient authorization](patient-authorization.md).

### Queue integration acceptance

See [C1I5 acceptance](phase-c1i5-integration-acceptance.md) for verified boundaries and remaining manual checks.


## Queue integration handover

Walk-in sessions and tickets are implemented. Clinical encounters remain a separately designed future module. See [C1I6 queue handover](phase-c1i6-queue-handover.md).


## Laboratory catalogue foundation

The staff-only catalogue routes are under `/api/v1/laboratory/catalogue/`.
They configure and publish laboratory definitions independently of clinical
encounters, revenue systems and patient portal services. Publication requires
a distinct, eligible approver and leaves a versioned record. Clinical workflow
availability is disabled in C4A2. See [the catalogue contract](phase-c4a2-laboratory-catalogue.md).


## Laboratory order foundation

The `/api/v1/laboratory/orders/` namespace adds synthetic order submission,
scoped reads and early cancellation. Exact catalogue versions, panel membership
and accession identity are preserved after issue. All operations require the
isolated synthetic environment and scoped staff authorization.
See [the order contract and verification](phase-c4a3a-laboratory-orders.md).

## Laboratory specimen collection

The synthetic specimen routes expose outstanding collection tasks, assignment, protected barcode lookup and label issuance. They require the dedicated collection grant and continue to use the isolated C4A3A environment. See [C4A3B contract](phase-c4a3b-specimen-collection.md).


## C4A3C specimen disposition

The synthetic receiving API provides a performing-lab worklist, scoped barcode lookup, state-specific receiving commands, recollection and custody history. Order detail exposes derived specimen readiness. See [C4A3C](phase-c4a3c-specimen-disposition.md).

## C4A4A manual laboratory worklist and result entry

The synthetic worklist derives readiness from current accepted specimens. Bench mutations use scoped staff sessions and optimistic revisions. Manual observations retain exact specimen and catalogue provenance. Sealed results await independent verification, and terminal specimen invalidation makes affected results ineligible in the same transaction.

[C4A4A result entry](phase-c4a4a-laboratory-result-entry.md)

## C4A4B laboratory review API

The synthetic review ledger captures verifications, returns and authorizations. The scoped worklist and detail surface independent actions and coded blockers. Authorization requires a separate explicit confirmation and does not disclose or release a report.

[C4A4B laboratory result authorization](phase-c4a4b-laboratory-result-authorization.md)

## C4A4C critical notification contracts

Synthetic assessment and append-only communication events support the performing laboratory and Doctor inbox. Rule ambiguity, failure, unresolved recipients, invalidation and supersession remain visible. Clinical timing, transport and release policy still require approval.

[C4A4C critical result communication](phase-c4a4c-critical-result-communication.md)

## C4A5A laboratory report foundation

The internal synthetic report separates preparation, private PDF generation and scoped review. The immutable version includes authorized result and specimen provenance. Clinical issuance and patient disclosure are later checkpoints.

[C4A5A report foundation](phase-c4a5a-laboratory-report-foundation.md)

## C4A5B laboratory report lifecycle

Scoped Pathologists may issue, record exact-version disclosure clearance, register a fresh amendment or confirm withdrawal. The synthetic critical-result gate blocks unresolved communication and acknowledgment. Portal delivery remains separate.

[C4A5B report lifecycle](phase-c4a5b-report-lifecycle.md)

## C4A5D laboratory workspace

The integrated Carepoint staff workspace reads and writes through the existing synthetic LIS contracts. Catalogue authoring, operational staff workflows and patient disclosure each retain their own scope. Scope changes reset staff data, and authenticated preview reads use private storage. See the [C4A5D acceptance report](phase-c4a5d-laboratory-workspace-acceptance.md).

## C4A6A–C4A6C synthetic analyzer integration

Device registration, immutable versioned profiles with exact catalogue mappings, independent Pathologist approval, dedicated one-time machine credentials and durable encrypted intake (`POST /api/v1/laboratory/device/inbox/`) are separated from staff review and working-result import (`/api/v1/laboratory/analyzers/inbox/`). The loopback-only `simulate_analyzer` command tests valid, duplicate, conflict, unknown-barcode, invalid-unit, unmapped-code, stale-profile, suspended and revoked scenarios without bypassing intake. Clinical activation remains disabled. See [C4A6A](phase-c4a6a-analyzer-foundation.md), [C4A6B](phase-c4a6b-analyzer-result-import.md) and [C4A6C](phase-c4a6c-analyzer-integration-acceptance.md).

## C4A7D acceptance checkpoint

The synthetic encounter-to-laboratory contract and its local deployment
boundaries are documented in [C4A7C](phase-c4a7c-emr-lis-integration.md).
Read the [final acceptance report](phase-c4a7d-final-integration-acceptance.md)
for verification, pending local migrations, RBAC synchronization and the
manual acceptance checklist. Real clinical operation and billing remain deferred.
