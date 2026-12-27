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
portal and walk-in queue workflows. Cross-app foreign keys are real PostgreSQL relationships.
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
