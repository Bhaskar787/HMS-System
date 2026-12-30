# C4A7C — Synthetic EMR and LIS integration

## Approved boundaries

The authoritative EMR encounter remains the visit identity. The existing LIS order
service creates synthetic orders, pins published catalogue versions and uses the
existing command receipt and idempotency key. An optional protected encounter
foreign key links a new order to its visit. Existing standalone orders retain a null
link. The requesting department is the encounter department; the performing
department is resolved from the published catalogue and may differ.

Ordering requires the active treating doctor, current encounter, `emr.write`,
`laboratory.order_place`, current staff and patient authorization, synthetic
provenance, enabled modules and isolated local PostgreSQL. The service rechecks
scope under transaction locks. No new role grants or superuser bypass are added.

## Clinical reports

The encounter workspace reads only current issued, eligible report versions for
the same patient and facility. A current authorized treatment relationship,
`emr.read` and `laboratory.clinical_read` are required on each request.
Existing department patient grants or facility-wide registration read authority
remain independently necessary. Withdrawn, invalidated, superseded and unissued
versions are excluded. Private PDF downloads repeat the checks and verify artifact
integrity. Views and downloads record security audit events without clinical values.
Internal laboratory worklists and editable results remain separate.

## Lifecycle and locking

Encounter completion does not complete laboratory work. Outstanding orders retain
their original patient, clinician and department references. Department
deactivation and patient merge check unresolved laboratory dependencies; existing
specimen protections remain in force. An eligible current issued report or
cancelled order resolves the order for the dependency check. Staff suspension
remains available immediately. Laboratory work reassignment must use the
existing authorized work-assignment workflow; original ordering attribution is
never rewritten. No automatic cancellation, signing or report modification occurs.

Order submission locks the authorized scope and patient, then the encounter,
and checks the performing department before writing the order and receipt.
Lifecycle operations lock their resources before checking dependencies. Report
reads and downloads lock the order and version while checking current eligibility.
Patient access and provenance are revalidated before disclosure.

## API and workspace

Use the existing `POST /api/v1/laboratory/orders/` with an optional integer
`encounter_id` and a stable `Idempotency-Key`. The requesting department is
selected with `X-Department-Code`. Use the existing clinical order list with
`encounter_id` for visit orders.

The published catalogue for an authorized encounter is available at
`GET /api/v1/laboratory/orders/encounters/{encounter_id}/catalogue/`.
Select the encounter's clinical department in the workspace before ordering.
The catalogue may include tests performed by a different authorized laboratory department.

The read-only clinical endpoints are
`GET /api/v1/laboratory/orders/encounters/{encounter_id}/reports/` and
`GET /api/v1/laboratory/orders/encounters/{encounter_id}/reports/{version_id}/pdf/`.
The doctor workspace shows published test selection, visit orders, specimen
status, eligible issued reports and applicable recipient critical notifications.
Collection, review, authorization and portal disclosure remain separate LIS
operations with their existing independent permissions.

## Future billing contract

A future billing consumer should reference the immutable order ID, accession,
facility, patient, pinned test versions and explicit order lifecycle events.
Define separately the billable event, pricing version, cancellation adjustments,
idempotent delivery and reconciliation before implementation. Encounter completion
and report issuance do not establish payment clearance. No invoice, payment or
billing integration is implemented.

## Deployment and verification

Migration `laboratory.0025` adds a nullable protected relationship and depends on
`emr.0006`. Review the migration plan before any separately authorized deployment.
Synthetic testing uses disposable PostgreSQL. Real laboratory operations, production
instrument connections and billing remain disabled. Existing customized RBAC
grants are preserved.

Verification on disposable PostgreSQL passed 1,084 backend tests, including
eight focused clinical workspace tests. Fresh migration and a populated
laboratory migration rehearsal passed. Django checks, migration drift checks,
strict OpenAPI validation and Python compilation passed. Frontend build,
TypeScript, lint and 83 tests passed. Both Git whitespace checks passed.

The synthetic browser check verified catalogue selection across departments,
order placement and specimen status. The full specimen-to-portal workflow
was verified by automated tests, including authorization and concurrency
checks. Browser verification did not independently exercise report issuance
or portal disclosure.
