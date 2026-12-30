# Phase C4A3A laboratory orders and accessions

C4A3A adds a synthetic standalone order foundation on `bhaskar-lis`. It builds on the [C4A1 architecture](phase-c4a1-lis-architecture-design.md) and [C4A2 catalogue](phase-c4a2-laboratory-catalogue.md). Clinical laboratory operations are disabled. The only order lifecycle in this phase is synthetic submission, a cancellation request and independent early cancellation.

## Schema and accession policy

| Model | Purpose and protected relationships |
| --- | --- |
| `LabOrder` | UUID and protected references to the patient, server-created synthetic provenance, facility, requesting and performing departments, ordering practitioner and placing user. Stores requested time, `routine` or `urgent` priority, up to 280 characters of synthetic clinical context, source type and generated source request UUID, accession and sequence, and a revisioned cancellation history. Opaque encounter and EMR request fields are reserved and empty for synthetic orders. |
| `LabOrderedTest` | UUID, order, exact published catalogue version, deterministic position and kind. A panel grouping line pins the panel version. Its materialized test lines pin both the individual version and the selected catalogue membership. Standalone tests and panel members are result-bearing lines for future use. |
| `LabCommandReceipt` | UUID, order, actor, facility, command, idempotency key and request fingerprint. Unique per facility, actor, action and key. The receipt seals the order lines and preserves deterministic retries. |

The existing `NumberSeries` allocator uses `scope=Facility.code`, `series_type=LIS_ACCESSION` and an empty fiscal year. Allocation is transactional and the counter never resets. `LIS-A01-00000001` is the first accession for facility A01. Decimal sequences use at least eight digits. The rendered accession is globally unique and the sequence is unique within its facility. Cancellation retains the accession. Order UUID, source UUID, accession, patient UHID and future specimen barcode serve separate purposes.

Facility code is globally unique and the existing facility API exposes creation and read operations. An eligible code comprises up to ten uppercase ASCII characters from the permitted letters, digits, underscore and hyphen set, starting with a letter or digit. Incompatible existing codes fail closed during issuance. The order migration protects a numbered facility from code changes through PostgreSQL. Govern any facility recoding as a separate policy before rollout. [Core number allocator](../apps/core/services.py), [Relationships](reference/model-relationships.md).

## Synthetic boundary and local setup

All four order routes require a staff JWT and a loopback request in development or test with Django debug enabled. They also require both order settings in a private environment:

```sh
LABORATORY_SYNTHETIC_ORDERING_ENABLED=True
LABORATORY_ORDER_INTEGRATION_MODE=synthetic_disabled
```

Use a password-protected PostgreSQL instance bound to loopback, with a dedicated `hms_otp_dev_*` database and an explicit port. Django test databases use the generated `test_` prefix. The isolation gate checks the configured and live database name, server IP and port, requires the existing isolated local OTP configuration flag and rejects the legacy `hms_db` opt-in. It rejects database option overrides and requires an actual loopback web request. Both order settings are off by default. The existing readiness endpoint continues to report `clinical_operations_available=false`, independently of this synthetic boundary.

Use a synthetic patient created by the existing local registration provenance flow or a controlled test fixture. Order creation checks the active patient, its bound server-side synthetic provenance, account status, allowlisted synthetic phone, provenance digest and exclusive self contact. The order pins that provenance row. Department scope and current patient-access grants are evaluated separately. On later order reads, eligibility, account status, protected provenance linkage and scoped patient visibility still apply. These paths accept no client-supplied eligibility, ownership or synthetic marker.

Local verification reused the existing read-only Python environment and locally available frontend dependencies. All database commands used a new password-protected loopback cluster. Use the worktree's normal isolated dependency and environment setup for local development. [Environment](environment.md), [Local OTP isolation](local-otp-development.md), [Testing](testing.md).

## Order and cancellation behavior

1. Submit one to 30 requested definitions by exact published version UUID. The requesting department is the authorized department selected by the staff context. The service derives one performing lab from the selected definitions. A version must be currently effective at the requested timestamp and its performing department must still be approved.
2. A panel keeps its parent line and expands required members plus the submitted optional member version IDs. Ordering follows the request array and, inside each panel, the catalogue member position. Repeating a root test or panel intentionally creates separate lines, and selecting a test in multiple contexts preserves each occurrence. Duplicating an optional ID inside one panel request is invalid. A request may expand to at most 250 order lines.
3. An outdated, unpublished, off-facility or otherwise unavailable version causes a conflict with no catalogue substitution. Inconsistent routing across eligible versions or an invalid optional selection is a validation error.
4. The requesting doctor may request cancellation with a coded reason while the order is submitted. A different lab technologist or pathologist may approve early cancellation in the performing lab after the request. Each command requires the exact current revision. The transitions are `submitted → cancellation_requested → cancelled`. Priority is a stored label. It triggers no clinical triage or financial override.

The transaction checks JWT session, role and module state, active departments, patient grants and provenance, and the exact publication window. It allocates the accession, saves the order and lines, persists command receipt and writes mandatory security audit together. A failure rolls all of those effects back. Terminal order history, pinned lines, accessions and receipts are retained.

## Authorization and lifecycle

| Role | Default actions |
| --- | --- |
| Doctor | `laboratory.order_place`, `laboratory.clinical_read`, `laboratory.order_cancel_request` |
| Lab technologist and Pathologist | `laboratory.worklist_read`, `laboratory.order_disposition` |
| Other roles | No default order actions |

An eligible Doctor assignment and active NMC practitioner registration are required for clinical order actions. A recorded expiry must be current. Doctor visibility is limited to the ordering practitioner and selected requesting department. Worklist and disposition require a Lab technologist or Pathologist assignment in the approved performing department. Mutations require their action grant and the applicable read grant. Facility-wide grants still check the selected department. When either required action is department-only, the patient must have the existing live grant for that department. Staff home department and superuser or administrative flags supply no order authority. RBAC sync preserves customized roles and all five C4A2 default role mappings.

Catalogue and order mutations serialize on the same facility module flag. The order path follows practitioner, facility, module and scope checks before actor/role, patient/provenance and numbering writes. Contended staff/account locks fail safely rather than waiting across a conflicting lifecycle writer. Role and module changes that win their locks deny stale requests. Retirements that win the catalogue lock reject stale catalogue selections.

Active order references participate in facility and department deactivation previews and block those deactivations. Staff lifecycle previews identify unresolved orders without blocking security suspension or revocation. Order identities and practitioner attribution remain protected. Module disablement closes the API immediately after commit and keeps the history. Patient restriction, merge or loss of department access closes normal order visibility and mutation. The existing patient merge workflow is unchanged. This phase has no override to disclose or close a privacy-restricted order. Clinical governance must approve ownership reassignment and controlled exception disposition before broader operational use.

Audit events cover submission, cancellation request, cancellation, denied actions and integrity conflicts. They include safe resource references and coded state metadata. Request text, patient details, idempotency keys and credentials stay outside shared audit metadata.

## API contract

All paths are under `/api/v1/laboratory/orders/`. Use a staff JWT and an explicit `X-Department-Code`. The existing facility resolver accepts `X-Facility-Code`. Supply an `Idempotency-Key` for each POST. A valid identical retry returns the same currently authorized order. Using the key with different payload or department returns 409. List responses are paginated with 20 items by default and at most 100. The read scope is explicitly `clinical` or `worklist`.

| Method and path | Operation |
| --- | --- |
| POST `/` | Submit a patient UUID, priority, optional synthetic context and ordered array of `test_version_id` with optional `optional_member_version_ids`. Success returns 201 and authorized replay returns 200. |
| GET `/` | List by authorized read scope, with optional status, priority or exact accession filters. |
| GET `/{order_id}/` | Read scoped order detail with pinned ordered lines. |
| POST `/{order_id}/request-cancellation/` | Doctor supplies `expected_revision` and cancellation reason. |
| POST `/{order_id}/cancel/` | Independent authorized lab staff supplies `expected_revision` after a pending cancellation request. |

Invalid input returns 400, missing or invalid staff JWT returns 401, a denied order operation returns 403, an invisible order returns 404, and stale or conflicting commands return 409. Order responses use private, no-store caching. [OpenAPI](reference/openapi.json), [Operation index](reference/api-operations.md).

## Future integration contracts and outstanding decisions

- **EMR.** The owning EMR service should submit a signed investigation request with an immutable external request ID, optional line IDs, opaque encounter identity, patient UUID, facility, ordering practitioner, requesting department and pinned catalogue choices. An adapter must verify the source identity, encounter and treatment authority in the owning service, and check all cross-scope references before creating an order. The encounter and external request fields remain reserved until that validated integration has separate approval. Queue tickets and appointments do not establish encounter identity.
- **Billing and cashier.** Billing remains authoritative for financial eligibility and its scope, version, freshness and reason. A real workflow must evaluate the agreed billing gate before the relevant order operation. Missing, stale or unavailable financial decisions require approved handling and do not imply payment clearance. The explicit synthetic integration-disabled policy permits this isolated developer workflow only.
- **Clinical approvals.** Confirm usable facility codes, clinical priority meanings, order ownership and continuity after practitioner departure or privacy restrictions, financial holds, and overrides. C4A3B is the proposed specimen foundation. Its entry decisions include the physical barcode and label policy, collection identity, sample assignment, cancellation boundary, and lab acceptance and recollection rules.

## Migrations and verification

Migrations `0003_order_foundation` and `0004_order_guards` add the three order tables, indexes, constraints and PostgreSQL guards. The C4A2 migrations retain their `btree_gist` requirement. The order migrations seed no catalogue content, synthetic patients, accessions or RBAC grants. Use approved isolated targets for migrations and RBAC synchronization. The C4A3A rehearsals leave `hms_db` and the original `bhaskar` workspace untouched.

Verification includes exact catalogue pinning, required and optional panel expansion, duplicate order semantics, authorized and denied requests, cancellation and retained identity, pagination, custom grants, rollback on failed item or audit writes, and PostgreSQL races for accession allocation, same-key retries, catalogue retirement, module disablement and role revocation.

| Check | Evidence |
| --- | --- |
| Full backend | 841 tests passed on disposable loopback PostgreSQL. |
| Focused LIS | 36 tests passed, including 18 new order tests and four PostgreSQL concurrency tests. |
| Queue and scheduling | 307 tests passed. |
| Frontend | 79 tests passed. TypeScript, the production build and lint passed. |
| PostgreSQL | Fresh installation and upgrade from checkpoint 072541a through C4A2 and C4A3A passed. The upgrade preserved an issued catalogue definition and a customized Doctor role. btree_gist and all 11 LIS tables verified. |
| Static verification | Django checks, migration drift, strict OpenAPI, Python compilation and whitespace checks passed. |

## Changed files

- The order implementation is in `backend/apps/laboratory/order_*.py`, with registration in `models.py`, shared HTTP helpers in `views.py`, and unresolved scope queries in `selectors.py`. Strict payload rejection in `serializers.py` now returns a structured 400 for unknown fields.
- PostgreSQL changes are in `backend/apps/laboratory/migrations/0003_order_foundation.py` and `0004_order_guards.py`. Synthetic fixtures and concurrency tests are in `backend/apps/laboratory/tests_orders.py`. The patient foreign-key inventory test now explicitly verifies the added initially deferred order relationship.
- Existing module settings, route registration, schema enums, RBAC catalog/display names and deactivation dependency previews were extended in `backend/config/`, `backend/.env.example` and `backend/apps/identity/`.
- Architecture, workflows, API, security, RBAC, database and developer references were updated, including the generated model diagram, OpenAPI and both developer PDFs.
