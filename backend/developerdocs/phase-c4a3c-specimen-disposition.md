# Phase C4A3C specimen disposition and recollection

C4A3C adds synthetic receiving, assessment, recollection requests and custody history on `bhaskar-lis`. It builds on the [C4A1 design](phase-c4a1-lis-architecture-design.md), [C4A2 catalogue](phase-c4a2-laboratory-catalogue.md), [C4A3A orders](phase-c4a3a-laboratory-orders.md) and [C4A3B collection](phase-c4a3b-specimen-collection.md). Clinical laboratory readiness remains disabled.

## Receiving, disposition and custody

| Action | State transition | Evidence |
| --- | --- | --- |
| Receive | Collected to received | Scan or find the exact specimen in the performing lab. Submit an explicit audited command. |
| Accept | Received to accepted | Record a distinct assessment command. Acceptance can enable readiness for dependent tests. |
| Reject | Received to rejected | Record a synthetic structured rejection reason. Deactivate all current slots on this specimen. |
| Invalidate | Accepted to invalidated | Record a synthetic structured invalidation reason. Deactivate all current slots on this specimen. |
| Request recollection | Rejected or invalidated remains unchanged | Append one request for the affected slots and make them visible to the original collection department. |

The synthetic reason lists contain only explicitly named fixture values, including a synthetic identity hold. Approval of real acceptance criteria, decision roles and custody handling is separate. Operators can record receipt and acceptance as separate actions with two event entries. A receiving scan is read-only. The existing early-cancellation boundary stays closed after first collection. Rejected and invalidated specimens retain their original barcode, identity and history. Storage, transfers, disposal and reopening are outside these custody commands.

Each new specimen event stores actor, department, server timestamp, ordered revision, prior and new state, and applicable coded reason. The receiving workflow records the performing lab as location. Collection and label events record the collection department. Existing C4A3B events remain preserved, including absent state/location fields. The receiving history returns only a scoped specimen's paginated events.

[Lifecycle diagram](diagrams/laboratory-specimen-disposition.mmd).

## Recollection and assignment integrity

A terminal disposition deactivates every active assignment on the affected physical specimen in the same transaction. Other physical specimens on the order retain their own dispositions and assignments. A terminal attempt becomes outstanding collection work only after an authorized recollection request. The request creates a history event and leaves physical identification to the existing collection command.

Each replacement assignment points to its preceding assignment. The predecessor must be inactive, belong to the same ordered test and exact pinned requirement, and have a recollection request on its specimen. A predecessor can have one successor. A partial unique constraint allows at most one current assignment per ordered-test requirement slot. Repeated loss can be handled through another separately authorized terminal disposition and request on the new attempt. Every replacement has its own opaque barcode and custody history. Multi-slot sharing still requires the published group and identical specimen and container types. A specimen-level decision affects all active assignments on that specimen. An assignment-specific suitability decision needs separate policy approval.

## Readiness and order progress

A result-bearing ordered line exposes `ready_for_testing=true` once every pinned required slot has a current accepted specimen. An optional specimen does not block readiness. A received specimen or a collected replacement does not satisfy the accepted requirement. Rejection, invalidation or a pending replacement leaves the affected required slot unsatisfied. Panel grouping rows do not become result-bearing.

The order detail exposes `specimen_ready` across its result-bearing lines while the order remains `in_progress`. Child readiness is queried from one PostgreSQL statement for the detail and the summary is derived from those flags. No separate persisted readiness copy needs reconciliation. Disposition advances both specimen and order revisions. The order lifecycle has no completed, tested or reported transition in this phase.

## Permission and scope

`laboratory.specimen_disposition` defaults to Lab technologist and Pathologist. The applicable role assignment must carry the explicit grant and match the operating scope and current professional record. In the synthetic setup, the Lab technologist profile uses NHPC and the Pathologist profile uses NMC. A recorded professional expiry must be current. The collector retains `laboratory.collect` and the existing collection qualifications. No role is added.

All receiving reads and writes require the approved performing lab, active staff JWT, enabled laboratory module, eligible patient and current patient access. Department-only grants require an active patient department grant. Facility-wide roles still select the performing department. Collection and label authorization continue to use the original collection department. The development path uses the isolated synthetic database and provenance checks from prior phases.

## API

Paths are relative to `/api/v1/laboratory/`. Use staff JWT and `X-Department-Code`. Mutating commands also take `Idempotency-Key` and `expected_revision`. Lists use the existing 20-row default and 100-row maximum. Responses are private and uncached.

| Method and path | Behavior |
| --- | --- |
| GET `receiving/` | Scoped list defaulting to collected and received specimens. Accepts a `status` filter, including terminal dispositions. |
| POST `specimens/lookup/` | Exact `barcode` in the body. Set `scope=receiving` for the performing lab. Existing callers default to collection scope. Response includes accession, collected time, expected types from pinned assignments, status and receipt eligibility. |
| GET `specimens/{id}/history/` | Paginated authorized custody events, including terminal history. |
| POST `specimens/{id}/receive/` | Record collected-to-received. |
| POST `specimens/{id}/accept/` | Record received-to-accepted. |
| POST `specimens/{id}/reject/` | Record received-to-rejected with a synthetic reason. |
| POST `specimens/{id}/invalidate/` | Record accepted-to-invalidated with a synthetic reason. |
| POST `specimens/{id}/recollect/` | Request recollection once for a terminal specimen. |

Scans of unknown, cancelled, terminal or inaccessible specimens yield a non-disclosing resource response for an authorized receiving actor. Terminal records remain available through the scoped worklist and history. New label commands are limited to the collected state. A replay cannot issue a label for a terminal specimen. See [strict OpenAPI](reference/openapi.json) and the [operation index](reference/api-operations.md).

## Transactions, privacy and audit

Writes follow the established practitioner, facility, module and staff/role checks, then lock the patient/provenance, order and specimen records. Receipts replay only after a fresh authorization check. A cancellation request, expiry, restriction or a role/module/scope change that wins its lock prevents stale work. The order lock serializes disposition with its collections and provides a boundary for future bench commands.

PostgreSQL guards protect history, permitted transitions, event location and sequence, receipts and exact assignment lineage. Deferred checks require the event receipt and consistent assignment state before commit. Security audit records disposition commands, terminal reasons, replacement lineage, scope denials and integrity conflicts. Mandatory audit writes share the mutation transaction. Barcodes, patient details, and request secrets stay outside shared audit metadata.

The existing active-order dependencies block facility or department deactivation. Patient restrictions and grant loss close normal access while preserving original records. Collected specimen history continues to block merge under the existing C4A3B rules. Resolving a privacy-held specimen, changing identity, moving between labs and approving real physical custody need separate policy.

## Migrations, verification and C4A4

Migrations `0007_specimen_disposition` and `0008_disposition_guards` add lifecycle fields, active-slot constraints and PostgreSQL guards to existing LIS tables. No new table, order, specimen or clinical configuration is seeded. The existing `btree_gist` requirement remains. RBAC synchronization preserves customized roles. All migration, verification and RBAC commands used disposable PostgreSQL.

| Check | Verified result |
| --- | --- |
| Full backend | 879 tests passed on disposable loopback PostgreSQL. |
| Focused LIS | 74 tests passed, including 16 new disposition tests. |
| PostgreSQL concurrency | 20 tests passed, including eight new disposition race tests. |
| Queue and scheduling | 307 tests passed. |
| Frontend | 79 tests passed. TypeScript, lint and production build passed. |
| Fresh and upgrade | Fresh migration and upgrade from 072541a through C4A3B passed. The upgrade preserved the specimen, accession, assignments, old events, receipts and customized grants. A retained C4A3B specimen was then received under C4A3C. PostgreSQL verified btree_gist and all 14 LIS tables. |
| Static verification | Django checks, migration drift checks, strict OpenAPI, Python compilation and whitespace checks passed. |

Before C4A4, approve bench responsibility, readiness rechecks under the same order lock, test-specific suitability, handling of invalidation after testing starts, result provenance and revision controls, and scope for manual clinical entry and review. Result entry, verification and report release remain outside C4A3C.

## Changed files

- The specimen model, collection/disposition services, serializers, selectors, views and routes are in `backend/apps/laboratory/specimen_*.py`. Order authorization, receipts, readiness fields and query projection are in `order_*.py`.
- PostgreSQL changes are in laboratory migrations `0007` and `0008`. Synthetic and concurrency regression tests are in `tests_disposition.py`.
- Identity RBAC definitions and OpenAPI enums were extended. Architecture, database, API, security, workflow and developer documents, generated references and both PDFs were updated.
