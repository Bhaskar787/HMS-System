# C4A4B laboratory result verification and authorization

C4A4B continues the synthetic laboratory workflow on `bhaskar-lis` from the C4A4A checkpoint. An independent lab technologist verifies a sealed result, and a separate pathologist explicitly authorizes it. Either reviewer can return the result at their stage. The report release, patient portal and critical communication boundaries remain pending.

## Lifecycle and decisions

| Current state | Action | Result |
| --- | --- | --- |
| Working | Assigned technologist completes and submits the current edit | Submitted and sealed |
| Submitted | Independent NHPC Lab technologist verifies the exact sealed edit | Independently verified |
| Submitted | Independent NHPC Lab technologist returns with a synthetic reason | Returned |
| Verified | Independent NMC Pathologist prepares a confirmation and authorizes | Clinically authorized within the synthetic workflow |
| Verified | Independent NMC Pathologist returns with a synthetic reason | Returned |
| Returned or specimen-invalidated | Assigned technologist opens the next numbered revision with a new accepted baseline | Fresh working revision with no prior observations or decisions |
| Submitted, verified or authorized with a pinned specimen that is invalidated | Existing custody transaction marks the result ineligible and audits the change | Historical result and decisions are retained |

Verification and authorization use the same sealed edit generation. Starting a correction sets `supersedes_id` to the exact predecessor. It starts with a blank observation snapshot, requires fresh entry and submission, and requires new verification and authorization. No transition returns an old result to working. A result can retain a historical authorized state with an invalidation marker, so any later release implementation must check current revision and specimen eligibility independently of historical state.

[C4A4B workflow](diagrams/laboratory-result-review.mmd) · [Model relationships](diagrams/model-relationships.mmd)

## Database and authorization

Migration `0011_review_foundation` adds `LabReviewDecision`, `review_version`, the protected predecessor link on `LabResultSet` and expanded lifecycle constraints. Old result records keep their IDs, exact edit generations and specimen history. Migration `0012_review_guards` backfills predecessor links from consecutive C4A4A result numbers and installs decision and transition guards. The migration does not fabricate review decisions or grant permissions. Downgrading past the review guards after decisions exist is blocked to retain the ledger.

Each decision records a UUID, result number, exact sealed edit, decision sequence, decision type, reviewer and practitioner IDs, professional role, facility, performing department, timestamp, and a controlled reason for return. A unique decision sequence and one decision of each type per result protect against duplicates. PostgreSQL rejects direct review state changes without a ledger entry, enforces exact current result and specimen integrity, and applies the state transition from the inserted decision. Observations and specimen evidence remain append-only.

| Permission | Default role | Authority |
| --- | --- | --- |
| `laboratory.result_verify` | NHPC Lab technologist | Verify or return an independently eligible submitted result. |
| `laboratory.result_authorize` | NMC Pathologist | Authorize or return an independently eligible verified result. |
| `laboratory.worklist_read` | Existing eligible bench roles | Read scoped result and review history. |

The review worklist requires one new review grant and the existing worklist read grant. Active staff JWT, current registration, live scoped role assignment, active performing department, laboratory module, synthetic database gate and applicable patient access all apply. Facility-wide grants stay bound to that facility. The reviewer must differ from every contributor to the result revision. This includes the opening actor, submission actor and anyone who edited an earlier generation or saved an empty working snapshot. A verified-stage reviewer must also differ from the independent verifier. Changing an actor's role does not bypass this separation. Explicit permission sync retains customized roles.

## Reference rules and blockers

The review view displays the pinned specimen context and the reference status recorded on the sealed observations. Verification can record independent review of an otherwise intact result with a missing or ambiguous reference, so the pathologist can return it. Authorization fails closed for missing and ambiguous rules and unavailable observations. A numeric or coded observation without an approved matching rule remains unresolved. Text observations keep their existing not-applicable status. There is no override and no automatic interpretation, conversion, critical-action policy or authorization.

At each review action, the service rechecks the exact revision, active accepted specimens and their pinned assignment lineage, published test version, complete required observations and matching parameter type and unit. The review queue and result detail expose actions and coded blockers. For example, `ambiguous_reference`, `specimen_invalidated`, `result_contributor`, `independent_verifier` and `superseded` require different handling. The queue response omits observations, patient identifiers, contact details and raw barcodes. Full observations and proof are available through scoped result detail.

## API contract

Routes below are relative to `/api/v1/laboratory/`. Select the performing department using `X-Department-Code`, and use `X-Facility-Code` as required by the existing resolver. Responses are private and use `no-store`.

| Method | Route | Purpose |
| --- | --- | --- |
| GET | `review-worklist/` | Scoped, paginated review queue with state, exact versions, available actions, eligibility and blocking reasons. |
| GET | `results/{id}/` | Scoped exact result detail, including observations, predecessor, current review version and available actions. |
| GET | `items/{id}/results/` | Paginated numbered revisions, including historical and invalidated revisions. |
| GET | `results/{id}/reviews/` | Paginated append-only decision history, newest decision first. |
| POST | `results/{id}/verify/` | Independently verify an eligible submitted revision. |
| POST | `results/{id}/return/` | Return a submitted or verified result with `synthetic_value_check` or `synthetic_context_check`. |
| POST | `results/{id}/authorize/preview/` | Recheck eligibility and issue a short-lived state-bound confirmation. |
| POST | `results/{id}/authorize/` | Consume the confirmation and explicitly authorize a verified result. |

All review commands include `expected_revision` for the exact sealed edit generation and `expected_review_version` for the last review sequence. A new submission is review version 0. Verification advances it to 1. Authorization advances it to 2. Return from either stage records its own decision at the next sequence. Verify, return and authorize also require `Idempotency-Key`. Repeating the same scoped command key and inputs returns its original receipt after authorization checks. A conflicting reuse returns 409. Final authorization requires the `confirmation` from preview and `confirmed: true`. The receipt uses the existing five-minute lifecycle confirmation, is bound to the actor, scope and exact state, and is consumed atomically.

The queue supports `status`, `accession`, `performing_department_id`, `submitted_from` and `submitted_through`. Date bounds are inclusive in the configured time zone. The default queue is pending submitted and verified work. Explicit status filters also support authorized, returned and invalidated sealed results. Existing pagination defaults to 20 and caps at 100. Unknown requests return 400, lack of permission returns 403, unavailable scoped records return 404, and a stale or blocked transition returns 409.

## Concurrency, audit and release boundary

Review writes follow the shared staff, facility, patient, order, item and result lock order. Specimen disposition uses the same order boundary. If invalidation wins, review is refused. If authorization wins first, the custody transaction preserves both decisions and marks the result ineligible. A competing return or stale decision cannot overwrite a committed transition. Corrections revalidate the accepted baseline and can only supersede the latest returned or invalidated revision.

Successful decisions, correction creation and review invalidation audit together with the business mutation. Stale or blocked review decisions and authorization denials are audited through the existing security audit mechanism. Audit metadata contains IDs, sequence and reason codes. Result values, patient contact details, credentials and clinical narratives stay out of the general security audit. No Django Admin registration or generic deletion route is added.

Clinical authorization remains a separate state from report release. The phase exposes no release operation, report generation, public link, portal result delivery, critical communication, patient notification or analyzer connection. The staff UI can consume the permission-aware API responses through the existing Carepoint workspace in a later phase.

## Verification

All database checks used disposable loopback PostgreSQL and synthetic records. A clean installation applied all migrations and confirmed 18 laboratory tables and `btree_gist`. A populated C4A4A upgrade preserved two sealed results, their exact observations, specimen invalidation and replacement provenance, and customized RBAC grants. Neither migration synthesized review decisions.

| Check | Result |
| --- | --- |
| Full backend | 906 tests passed |
| Focused LIS | 101 tests passed, including 16 C4A4B tests |
| PostgreSQL concurrency | 27 tests passed, including four C4A4B races |
| Queue and scheduling | 307 tests passed |
| Frontend | 79 tests passed |
| Static and contract checks | TypeScript, frontend build and lint, Django checks, migration drift, strict OpenAPI validation, Python compilation and Git whitespace checks passed |

## Changes and remaining approvals

- New laboratory files: `review_models.py`, `review_selectors.py`, `review_services.py`, `review_serializers.py`, `review_views.py`, `tests_reviews.py`, `migrations/0011_review_foundation.py` and `migrations/0012_review_guards.py`.
- Existing laboratory files: `models.py`, `order_access.py`, `result_models.py`, `result_selectors.py`, `result_serializers.py`, `result_services.py`, `result_urls.py`, `result_views.py` and `views.py`.
- Platform files: `apps/identity/rbac.py`, `apps/identity/rbac_catalog.py` and `config/schema_enums.py`.
- Developer guides: `README.md`, `architecture.md`, `backend-guide.md`, `database-guide.md`, `api-reference.md`, `security.md`, `workflows.md`, `development-progress.md`, `known-limitations.md` and `HMS_Backend_Architecture_and_API.md`.
- References and diagrams: `reference/openapi.json`, `reference/api-operations.md`, `reference/default-role-permissions.md`, `reference/model-relationships.md`, `diagrams/model-relationships.mmd` and `diagrams/laboratory-result-review.mmd`.
- PDF and reference generation: `tools/generate_pdfs.py`, `tools/generate_references.py`, `HMS_Developer_Guide.pdf` and `HMS_Backend_Architecture_and_API.pdf`.
- The API exposes the sealed or latest snapshot for each numbered result. Earlier working edit generations remain stored. Clinical production approvals still include approved reason codes, reference exceptions and unavailable findings, identity assurance for authorization, critical communication, report release, disclosure, amendments and withdrawal.
- Existing session checks and the state-bound confirmation protect the synthetic authorization. A production step-up authentication or signing requirement needs a clinical and security policy decision before activation. There is no clinical activation in this checkpoint.

C4A4C requires approval after C4A4B verification.
