# Phase C4A3B specimen collection and barcode identification

C4A3B adds synthetic collection, exact specimen assignment and synthetic label issuance in `bhaskar-lis`. It builds on [C4A1 architecture](phase-c4a1-lis-architecture-design.md), [C4A2 catalogue](phase-c4a2-laboratory-catalogue.md) and [C4A3A orders](phase-c4a3a-laboratory-orders.md). Clinical laboratory readiness stays disabled. Receipt and specimen disposition are separate C4A3C decisions.

## Schema and assignment

| Model | Stored evidence and relationships |
| --- | --- |
| `LabSpecimen` | UUID, protected order, collection department, qualified practitioner, server collection timestamp, configured specimen/container codes, globally unique barcode, `collected` status and revision. |
| `LabSpecimenAssignment` | UUID and protected references to the physical specimen, the result-bearing ordered test and its exact pinned catalogue specimen requirement. An order can have multiple specimens. An explicitly compatible specimen can satisfy multiple test requirement slots. |
| `LabSpecimenEvent` | UUID, protected specimen and actor, ordered revision/sequence, event timestamp, collection or label action and coded reprint reason where applicable. The existing command receipt optionally points to the exact specimen event for authorized retry. |

An outstanding slot is derived from a result-bearing ordered test's pinned version and an unfulfilled specimen requirement. Panel grouping rows create no specimen tasks. Required and optional specimen slots are identified separately. The collection selector paginates orders, and each result includes its outstanding slots and order revision. Earlier orders remain pinned to their original catalogue definitions after retirement.

Catalogue drafts accept an optional `sharing_group` per specimen requirement. A published value is immutable. Every selected slot must agree on the exact configured specimen and container type. For sharing, the slots must all be in the same order and carry the same explicitly approved, nonblank sharing group. An equal type or container alone conveys no sharing permission. Migration defaults historical sharing to blank. Establish compatibility through a new published version for future orders. The [model relationship diagram](diagrams/model-relationships.mmd) shows the joins.

## Collection and early cancellation

1. Open the collection queue for the requesting department. Choose a scoped order and use its revision and exact ordered-test and requirement IDs.
2. Confirm the synthetic patient's display name and UHID against the order. The server verifies active patient access and existing synthetic provenance before accepting the confirmation. It rechecks the performing laboratory route and selected requirements.
3. Submit the specimen/container codes and selected slot pairs as one command. The service materializes the specimen, allocates its barcode, assigns the slots, appends a collection event, advances the order and records mandatory security audit and the command receipt in one transaction.
4. The order moves from `submitted` to `in_progress` at first collection. Later collections advance the revision. Fulfilled slots leave the collection queue. The order remains eligible for outstanding slots in `in_progress`.
5. Early cancellation remains available for an eligible uncollected order. A pending cancellation request blocks collection. An issued specimen blocks early cancellation, with the original order, assignment and accession preserved.

See the [collection state diagram](diagrams/laboratory-collection.mmd). Collection uses the requesting department in this phase. A separate collection department or reassignment of a collection task requires a later policy decision.

## Barcode and label lifecycle

The server generates 96-bit random opaque identifiers encoded as 24 uppercase hexadecimal characters. The database enforces uniqueness and guards against identity changes and deletion. Allocation retries a detected collision through a savepoint. Scanning an identifier is a scoped lookup using an authenticated POST body. Possessing the barcode supplies no authority.

An authorized collector issues the first label using the current specimen revision. Later reprints use the reprint command with a coded reason and the current revision. Every accepted command appends actor, time and sequence and stores an idempotency receipt. The label is a synthetic SVG representation with facility code, accession, specimen type, collection timestamp, original barcode and a prominent synthetic marker. The barcode value alone is encoded as Code 39. A reprint returns the original identifier and representation. Output failure can be retried or recorded as a reprint independently of specimen creation. No physical printing integration is involved. [Code 39 reference](https://www.expresscorp.com/wp-content/uploads/2023/02/USS-39.pdf).

The synthetic template is for isolated testing. Clinical approval must establish label stock/dimensions, symbology and scanner support, patient identification, bedside matching and controlled reprint behavior before any physical use.

## Permissions and development boundary

| Actor | Authority in C4A3B |
| --- | --- |
| Nurse | Default `laboratory.collect`. Also requires active staff, current NNC registration, assignment on the selected facility/department and patient visibility. |
| Other qualified staff | Existing roles may carry an explicitly approved customized `laboratory.collect` grant. The same registration and scope checks apply. No new role is seeded. |
| Lab staff, administrators and Django superusers | The collection action requires its own explicit grant and professional eligibility. Order worklist, broad lab and administrative grants supply no collection authority. |

Department-scoped collection requires the existing live patient department grant. Facility-wide collection still requires the selected requesting department to match the order. Views and mutations use the original synthetic environment gate: a staff JWT, approved local patient provenance, loopback web request, verified disposable loopback PostgreSQL connection and the existing explicit synthetic settings. Clinical readiness stays disabled regardless of those settings. See [isolated setup](phase-c4a3a-laboratory-orders.md#synthetic-boundary-and-local-setup).

## API

Use a staff JWT and `X-Department-Code`. `X-Facility-Code` selects the authorized facility when needed. Collection listing returns 20 orders by default, with a maximum of 100, and accepts an optional `order_id` filter. Mutations require `Idempotency-Key` and `expected_revision`. Responses use private, no-store caching.

| Method and path | Contract |
| --- | --- |
| GET `/api/v1/laboratory/collection/` | List scoped orders with outstanding pinned requirements, identity confirmation fields and current revision. |
| POST `/api/v1/laboratory/orders/{order_id}/collect/` | Confirm synthetic identity and submit specimen/container types and selected `ordered_test_id` and `requirement_id` pairs. New collection returns 201. An authorized replay returns 200. |
| POST `/api/v1/laboratory/specimens/lookup/` | Look up an exact barcode from a JSON body and return the in-scope specimen and assignments. |
| POST `/api/v1/laboratory/specimens/{specimen_id}/label/` | Record first issuance and return the synthetic representation. |
| POST `/api/v1/laboratory/specimens/{specimen_id}/label/reprint/` | Record a reprint with coded reason and return the same barcode and synthetic representation. |

Invalid inputs/assignments return 400. Inaccessible scope and resources return 403 or 404. Revision, lifecycle, slot and conflicting idempotency states return 409. [Strict OpenAPI](reference/openapi.json), [Operation index](reference/api-operations.md).

## Integrity, lifecycle and audit

The collection and label commands reuse the C4A3A facility/module and identity lock order, then the patient/provenance and order locks. Label mutations also lock the specimen. The database enforces one assignment per ordered-test requirement slot, barcode uniqueness, immutable collected identity/history and exact pinned requirement compatibility. Deferred constraints require fulfilled assignments, order progress, an event and a receipt before a specimen write can commit. Role, module, patient and cancellation changes that win their locks deny stale collection. Same-key retries recheck authority before materializing a response.

Existing active-order dependencies block facility and department deactivation. A specimen keeps its original order, patient and qualified collector attribution. Patient restriction, grant loss and module disablement close normal collection and label access without discarding specimens. An active specimen on either identity blocks patient merge, including at the PostgreSQL boundary. Clinical governance must approve handling of privacy-held specimens and cross-department handoff before introducing operational disposition or custody.

Security audit records collection, assignment, barcode issuance, label issuance, reprint, denials and identity/scope conflicts. Business events and mandatory mutation audit commit together. Shared audit metadata records resource references, action, revision, assignment count or coded reason. Specimen barcodes, patient names, UHIDs, contacts and clinical observations stay outside the audit metadata. Barcode lookup places the scan in a POST body and access-log configuration must keep that body private.

## Migrations and verification

Migrations `0005_specimen_collection` and `0006_specimen_guards` add the three tables, catalogue sharing field, order progress, receipt linkage and PostgreSQL guards. The existing `btree_gist` requirement remains. The migrations create no specimens, label events, catalogue values or RBAC grants. Apply and synchronize permissions only in a separately approved environment. The rehearse-and-test target for C4A3B is a new disposable loopback PostgreSQL database.

| Check | Verified result |
| --- | --- |
| Full backend | 863 tests passed on disposable loopback PostgreSQL. |
| Focused LIS | 58 tests passed, including 22 new specimen tests. |
| PostgreSQL concurrency | 12 tests passed in the standalone LIS race run, including seven new specimen races. |
| Queue and scheduling | 307 tests passed. |
| Frontend | 79 tests passed. TypeScript, lint and production build passed. |
| Fresh and upgrade migrations | Fresh install and upgrades from checkpoint 072541a, C4A2 and C4A3A passed. PostgreSQL verified btree_gist and all 14 LIS tables. Earlier definitions, accession, order, command receipt and customized Nurse grants were preserved. |
| Static verification | Django checks, migration drift checks, strict OpenAPI validation, Python compilation and whitespace checks passed. |
| Synthetic label validation | Two generated SVG labels were rasterized with AppKit. An independent pixel scan decoded both exact Code 39 identifiers using ReportLab reference patterns. Physical printer and scanner verification are pending clinical approval. |

All test, migration and RBAC synchronization commands targeted disposable databases. The original workspace was accessed only to read the existing Python environment.

## Files and next phase

The specimen model, service, selector, SVG renderer, serializers and API are under `backend/apps/laboratory/specimen_*.py`, with tests in `tests_specimens.py`. The order and catalogue models/services extend progress, eligibility, idempotency and pinned sharing. The RBAC catalog adds `laboratory.collect`. The merge preview and PostgreSQL guard protect collected specimen relationships. The API contract, architecture, workflows, relationship diagram and existing developer PDFs are regenerated.

C4A3C requires approval of receiving roles and scope, scanner validation, acceptable specimen criteria, quarantine/rejection reasons, custody history, replacement identifiers and reconciliation of held specimens. C4A3B does not receive, accept, reject, invalidate, recollect, transfer, store or dispose of a specimen.
