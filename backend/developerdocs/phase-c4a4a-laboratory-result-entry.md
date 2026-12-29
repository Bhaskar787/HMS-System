# C4A4A laboratory worklist and manual result entry

This checkpoint adds a synthetic performing-lab worklist, assignment, typed manual observations and sealed submissions for future independent verification. It uses C4A3C specimen acceptance and recollection and C4A2 published catalogue versions. Clinical laboratory operations remain disabled. Result verification, clinical authorization, release, report delivery and analyzer integration require later approval.

## Worklist and state transitions

The worklist includes result-bearing order lines and selected panel children. A panel group is an order structure and has no specimen or result of its own. The service sorts urgent work first, then by request timestamp and item UUID. Server-side pagination defaults to 20 and caps each page at 100. Facility, performing department and patient visibility are applied before counting or returning rows.

| Workflow state | Condition |
| --- | --- |
| Awaiting collection | A required slot has no active assignment and has no outstanding terminal assignment. |
| Awaiting receipt | Required slots are assigned, and at least one current required specimen is still collected. |
| Awaiting specimen acceptance | Required specimens are present and one or more are still awaiting acceptance. |
| Recollection required | A terminal assignment for a required slot has no replacement. A replacement follows the normal collection and receiving states. |
| Ready for testing | Every required slot has a current accepted specimen, and there is no usable result revision. |
| Result entry in progress | Required specimens are ready and a current working result exists. |
| Submitted for verification | Required specimens are ready and the current result is sealed. Independent verification remains pending. |

When an item has several requirements, outstanding recollection takes precedence over collection, receipt and acceptance. The separate result status is `none`, `working`, `submitted` or `invalidated`. Historical invalidation remains visible in result history after the worklist moves to a new current result. Specimen acceptance makes an item ready for bench work. The order lifecycle retains its existing state.

[Workflow source](diagrams/laboratory-result-entry.mmd) · [Model relationships](diagrams/model-relationships.mmd)

## Database and specimen provenance

| Record | Contents and protection |
| --- | --- |
| LabOrderedTest | The two additive fields hold the current assigned practitioner and monotonic work revision. Existing order lines start unassigned at work revision 1. |
| LabResultSet | A UUID per numbered manual result, with the exact order line and pinned test version, entry actor and time, edit revision, submission actor and time, and optional terminal specimen event. A partial unique constraint keeps one current result per line. |
| LabObservation | A UUID per pinned parameter and edit generation. Observations store a fixed-precision decimal and its original literal, a catalogue code, bounded text, or a synthetic unavailable reason. Original measurement units and applicable rule IDs are protected references. |
| LabObservationSample | A UUID linking the result to its original accepted assignments. A row without an observation pins a baseline assignment. Other rows associate an observation with the exact subset of that baseline used to obtain the value. Specimen identity, requirement, method and collection timestamp remain available through protected references. |

Migration `0009_bench_results` adds the assignment fields, result tables and constraints. Migration `0010_result_guards` extends the order-line guard and adds append-only observation and sample guards, result transitions, complete pinned provenance checks and a deferred specimen invalidation check. Existing order, catalogue, specimen and custody records keep their identifiers. Database migrations do not seed permissions.

An edit replaces the working snapshot by appending a full new observation generation. Prior generations remain in the database. The scoped result-history endpoint returns the latest generation of each numbered result, including invalidated records. The API has no separate endpoint for historical edit generations. Submission seals the current generation without changing its edit revision.

Custody invalidation updates the specimen, deactivates assignments and adds the exact invalidation event to every affected current result in the same transaction. The pre-existing observations and submission metadata remain preserved. The invalidation marker makes the result ineligible for subsequent review or release. After authorized recollection, receipt and acceptance, the technologist opens the next numbered result with a new specimen baseline. Prior observations and assignments cannot be copied forward by the API.

## Professional authorization

All bench routes require the existing loopback synthetic environment, staff JWT, enabled Laboratory facility module and eligible performing department selected by header. Staff employment, professional registration, effective role assignments and existing patient visibility rules apply. Scope derives from role assignments and the requested performing department. Home department alone grants no authority.

| Action | Default eligible role and permission |
| --- | --- |
| Browse worklist, detail and result history | Lab technologist or Pathologist with `laboratory.worklist_read` |
| Claim unassigned work, start, edit or submit owned work | NHPC Lab technologist with `laboratory.worklist_read` and `laboratory.result_enter` |
| Assign or reassign ready work to an eligible technologist | NMC Pathologist with `laboratory.worklist_read` and `laboratory.worklist_assign` |
| View through these bench routes as hospital administration, Doctor, Nurse, specimen collector or Patient | Outside the bench role policy |

A superuser must satisfy the same professional and scoped grants as any other account. Multiple-role accounts need the role corresponding to their eligibility and action. Assignment validates the assignee's own department and applicable patient access. A handover permits the current assignee to edit a working result while preserving earlier actors. Active submitted work is sealed against reassignment. RBAC sync preserves customized roles and must run only through the existing explicit sync process.

## Manual result input and reference rules

Provide one observation per exact pinned parameter. For numeric results send a JSON string, such as `"1.20"`, and the exact configured unit ID if the parameter has a unit. Numeric precision is capped by the pinned parameter and values are stored as decimals. Coded results must use a published code. Text is limited to 1,000 characters. Every observed value links to one or more pinned assignments. The only unavailable reason is `synthetic_unavailable`, which stands alone without an observed value, unit or sample.

Submission requires each required parameter and at least one observation. A structurally valid synthetic unavailable reason satisfies its parameter for this flow. An assignment supplied by the caller must be from this result's baseline and remain currently accepted.

Reference selection uses only approved reference rules in the pinned version, matched by parameter, exact specimen requirement, method, unit and collection date in the configured time zone. Approval of the version pins rules and their historical bounds. The service records `matched` for one unambiguous rule, `missing` for absent or incomplete rule coverage, `ambiguous` for multiple matching rules and `not_applicable` for text or synthetic unavailable. The value is never interpreted automatically. Submission records the unresolved state for specialist review. Critical values, conversions, demographic rules and release policy need separate clinical approval.

## API contract

All routes are under `/api/v1/laboratory/`. Select `X-Facility-Code` when needed by the common facility resolver and always send `X-Department-Code`. Pagination and scope apply to both list routes. Responses use `Cache-Control: private, no-store`.

| Method | Path | Contract |
| --- | --- | --- |
| GET | `worklists/` | Paginated worklist and derived statuses. |
| GET | `items/{id}/` | Exact test context, parameter definitions and accepted specimen assignments. |
| GET | `items/{id}/results/` | Paginated numbered revisions with current generation of each and specimen history. |
| POST | `items/{id}/claim/` | `expected_revision` is the current work revision. Claims require unassigned ready work. |
| POST | `items/{id}/reassign/` | Work `expected_revision` and eligible practitioner `assignee_id`. Also supports first assignment. |
| POST | `items/{id}/results/` | Work `expected_revision`. Opens a new working result and returns 201. |
| PATCH | `results/{id}/` | Result `expected_revision` and complete `observations` array. Omitted observations drop out of the new working snapshot. |
| POST | `results/{id}/submit/` | Result `expected_revision`. Seals the complete eligible revision. |

Worklist filters are `accession`, `performing_department_id`, `test_id`, `category_id`, `priority`, `collection_date`, `receipt_date`, `ready_for_testing`, `assigned_to_id`, `workflow_status` and `result_status`. Collection and receipt dates operate on current assignments in the configured time zone. Invalid payloads return 400, authority failures 403, unavailable scoped resources 404, and stale work or ineligible lifecycle operations 409. Retry a stale mutation only after reloading the item and revalidating the intended change. C4A3C custody commands continue using their command receipts and idempotency keys.

## Concurrency, privacy and audit

Mutations follow the established facility/module and staff authority locks, synthetic patient/provenance locks and order lock. Bench mutations then lock the ordered item and, when applicable, the result. Custody mutation and bench submission serialize at the shared order boundary. Assigned practitioner eligibility is rechecked before handover. A lock conflict or stale expected revision returns 409.

Assignment, reassignment, claim, creation, editing, submission and specimen invalidation audit writes commit with the corresponding business mutations. Authorization denials and integrity conflicts use coded endpoint names. General audit metadata is limited to IDs, revisions, counts and actions and contains no observation values, sensitive raw payloads, patient contact information or credentials. The bench worklist omits patient identity, contacts and raw barcodes. No generic delete, bulk editing endpoint or Django Admin registration is introduced.

## Verification

Verification used synthetic records and isolated loopback PostgreSQL. The populated C4A3C upgrade preserved an accepted specimen, custody events, accession, assignments and customized role grants. The clean install applied all migrations and created 17 laboratory tables with `btree_gist`. The two new migrations also rolled back to C4A3C and reapplied on a disposable copy.

| Check | Result |
| --- | --- |
| Full backend regression | 890 tests passed |
| Focused LIS | 85 tests passed, including 11 C4A4A tests |
| PostgreSQL concurrency | 23 tests passed, including claim versus assignment, concurrent edit and invalidation versus submission |
| Queue and scheduling | 307 tests passed |
| Frontend | 79 tests passed |
| Static and contract checks | Frontend build, TypeScript, ESLint, Django checks, migration drift, strict OpenAPI validation, Python compilation and Git whitespace checks passed |

## Files changed in C4A4A

- New laboratory files: `result_models.py`, `result_selectors.py`, `result_services.py`, `result_serializers.py`, `result_views.py`, `result_urls.py`, `tests_results.py`, `migrations/0009_bench_results.py` and `migrations/0010_result_guards.py`.
- Existing laboratory files extended: `models.py`, `order_models.py`, `order_access.py`, `specimen_disposition.py` and `views.py`.
- Platform integration: `identity/rbac.py`, `identity/rbac_catalog.py` and `config/urls.py`.
- Developer guides: `architecture.md`, `backend-guide.md`, `database-guide.md`, `api-reference.md`, `security.md`, `workflows.md`, `development-progress.md`, `known-limitations.md`, `README.md` and `HMS_Backend_Architecture_and_API.md`.
- Generated references: `reference/openapi.json`, `reference/api-operations.md`, `reference/default-role-permissions.md`, `reference/model-relationships.md` and `diagrams/model-relationships.mmd`. The phase workflow is in `diagrams/laboratory-result-entry.mmd`.
- PDF sources and outputs: `tools/generate_references.py`, `tools/generate_pdfs.py`, `HMS_Developer_Guide.pdf` and `HMS_Backend_Architecture_and_API.pdf`.

## Remaining approvals

C4A4B requires approval before implementation. Clinical governance still needs to approve unavailable-result reason codes, clinical reference context and any conversions, independent verification and authorization criteria, amendment and release rules, and future analyzer and report interfaces. The synthetic entry contract provides no clinical verification, approval, PDF result delivery or patient access. The complete frontend workspace is deferred until the result workflow contracts are stable.
