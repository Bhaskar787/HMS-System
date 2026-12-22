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

The five apps own core configuration, identity, patient records, scheduling and
portal workflows. Cross-app foreign keys are real PostgreSQL relationships.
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
