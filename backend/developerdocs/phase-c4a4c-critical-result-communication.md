# C4A4C critical result communication and acknowledgment

This checkpoint adds synthetic critical rule assessment, an in-app simulation, acknowledgment, and exception history on top of C4A4B. Clinical activation is pending. The workflow has no connection to messaging providers, external clinician directories, clinical report delivery or the patient portal.

## Assessment and activation boundary

The current independently verified result is assessed against published, explicitly approved critical catalogue rules. Each assessment pins the exact sealed result, observation and parameter through protected relationships. The selected critical rule, when there is one, is stored with the assessment outcome, provenance code and evaluator version. The actual value and unit remain on the observation. Specimen and method context come from its pinned assignment links and collection date.

| Outcome | Meaning in the synthetic workflow |
| --- | --- |
| Within configured limits | The numeric observation remains inside its configured limit boundaries, or its coded value does not match the configured critical codes. |
| Critical rule matched | The original numeric value crosses the configured boundary, including an excluded endpoint, or the original coded value matches a configured critical code. |
| Critical assessment unavailable | An applicable approved rule is missing, the value is unavailable, or the preserved unit, type or specimen context cannot be used. |
| Ambiguous critical rule | More than one pinned rule applies across the observation's specimen contexts. |

The rule selector requires one exact critical rule across all contributing specimens, matched on pinned catalogue version, parameter, requirement, method, unit and effective collection date. Missing and ambiguous outcomes remain visible as exceptions. Reference intervals and critical rules are evaluated separately. Neither missing rules nor unresolved assessments provide evidence of clinical safety. All numerical bounds and classifications exercised by tests are fictitious.

Verification records the assessment. A synthetic communication attempt requires subsequent pathologist authorization of the same current revision. This preserves the distinction between review and communication and excludes preliminary communication while clinical timing policy is pending. Report publication is a separate operation. Imported C4A4B history is preserved without automatic assessment or delivery. Staff can explicitly assess a current verified or authorized legacy revision through the scoped assessment endpoint.

## Communication and exception history

| Stage | Transition |
| --- | --- |
| Matched with eligible clinician | Communication pending. |
| Matched without eligible clinician | Recipient unresolved. Only the original ordering clinician can become eligible for a later attempt. |
| Synthetic simulation fails | Append a failure attempt. The doctor inbox remains empty for this notification. |
| Synthetic in-app delivery is recorded | Append a communication event and make the exact notification available in the recipient inbox. Status becomes acknowledgment pending. |
| Designated recipient acknowledges | Append a single exact-revision acknowledgment event. Treatment status and result authorization are separate concerns. |
| Result returned | Preserve the assessment and attempts and append the exact return decision. |
| New result opened after return or invalidation | Preserve the old record and append a supersession event with the replacement revision. The independently verified replacement receives a new assessment. |
| Pinned specimen invalidated | Preserve all earlier communication and acknowledgment and append the exact specimen invalidation. The notification becomes ineligible for acknowledgment or communication. |
| A delivered result is replaced by a revision without a matching critical finding | Keep the preceding delivery visible through the predecessor relationship and flag the correction for policy review. |

The status is a projection of immutable assessment and event records. Acknowledgment appears only after successful synthetic in-app delivery. Failure or lack of a recipient is an explicitly retained outcome, and retries remain deliberate manual simulation commands. No timers or automated escalation are configured.

[Critical communication workflow](diagrams/laboratory-critical-communication.mmd) · [Laboratory model relationships](diagrams/model-relationships.mmd)

## Recipient contract and permissions

| Permission | Default eligible role | Scope |
| --- | --- | --- |
| `laboratory.critical_notify` | NHPC Lab technologist or NMC Pathologist | Performing laboratory department and applicable patient access, with `laboratory.worklist_read`. |
| `laboratory.critical_ack` | NMC Doctor | Requesting department, applicable patient access, `laboratory.clinical_read`, and exact recipient of a recorded delivery. |

The only synthetic treatment relationship is the originating laboratory order. Its recorded ordering practitioner must still be the active Doctor who placed that order, with current professional registration and active role grants in the order's facility and requesting department. No caller can select a different doctor. Role and patient access are rechecked when simulation is recorded and again at acknowledgment. When a department-only assignment applies, its patient access grant must remain current. Restricted or merged patient records are outside both worklists. The current staff session and laboratory module are required. A generic administrator or superuser flag confers no clinical permission. Explicit RBAC synchronization preserves customized roles.

The Doctor's inbox receives only notifications already delivered to that account. Its history begins with delivery and includes subsequent events. The laboratory worklist remains facility and performing-department scoped. Neither notification response supplies patient identifiers, contact details, the raw laboratory value, or unsecured message text. The channel is explicitly `synthetic_in_app`.

## Database and concurrency

Migration `0013_critical_foundation` creates `LabCriticalNotification` and `LabCriticalEvent`. There is one immutable assessment per sealed observation, with protected facility, department, order, item, result, observation, optional rule, clinician and predecessor references. The event ledger retains actors and timestamps, attempts and outcomes, and links to the exact return decision, replacement result or specimen event. Unique notification-event sequences and command keys prevent duplicates. No RBAC grants or clinical configuration are seeded by the migrations.

Migration `0014_critical_guards` validates sealed provenance, rule association and decision-limit consistency. PostgreSQL blocks updates and deletes of either ledger and rejects duplicate or invalid transitions. Deferred guards require explicit history when a result is returned, superseded or invalidated. Reversing the guards after historical assessments exist is blocked to retain their evidence.

Commands use the existing authorization, patient, order, ordered-item and result locks, then lock the notification. The originating Doctor's current eligibility is rechecked before recording delivery or acknowledgment. Verification, correction, specimen invalidation and critical transitions share the same order lock. A communication that commits before invalidation remains historical. Invalidation that commits first makes the communication stale. Audit writes commit atomically with assessments, attempts, acknowledgments and history events. The general audit records identifiers, revision/sequence numbers and coded outcomes only.

## API contract

Routes below are relative to `/api/v1/laboratory/`. Select the facility with the standard resolver and send the performing laboratory department for laboratory access and the requesting department for recipient access. The optional `audience` distinguishes laboratory worklist from recipient inbox when the caller holds both kinds of authority.

| Method | Route | Purpose |
| --- | --- | --- |
| GET | `critical-notifications/` | Scoped paginated laboratory worklist or Doctor inbox. |
| GET | `critical-notifications/{id}/` | Exact alert context, status, outcome, timestamps, eligible actions and revision. |
| GET | `critical-notifications/{id}/history/` | Scoped paginated append-only attempts and lifecycle events. |
| POST | `critical-notifications/{id}/communicate/` | Record a local synthetic delivery or failure using `scenario: delivered` or `scenario: failed`. |
| POST | `critical-notifications/{id}/acknowledge/` | Record acknowledgment from the exact eligible Doctor after delivery. |
| POST | `results/{id}/critical-notifications/` | Assess a current independently reviewed sealed revision, including C4A4B legacy results. |

The list accepts `facility_code`, `performing_department_id`, `status`, `created_from`, `created_through`, `accession`, `recipient_id`, `outcome` and `audience`. Filters only narrow authorized rows. Date bounds are inclusive in the configured time zone. Pagination defaults to 20 items and caps at 100. A plain within-limits assessment is omitted unless explicitly filtered. The response uses `Cache-Control: private, no-store`.

Communication and acknowledgment require `expected_revision`, `expected_sequence` and an `Idempotency-Key`. An exact replay returns the original event after scope checks. Changed inputs or stale sequence return 409. Explicit result assessment uses `expected_revision` and `expected_review_version`, returns a creation count, and is idempotent at the sealed observation boundary. Invalid requests return 400, missing permission returns 403, and out-of-scope records return 404. Stale or ineligible commands return 409.

## Verification

Database verification used disposable loopback PostgreSQL and synthetic values and recipients. Fresh installation applied all migrations and confirmed 20 laboratory tables and `btree_gist`. The populated C4A4B upgrade preserved sealed observations, specimen invalidation and replacement, the independent verification and authorization decisions, and customized grants. Explicit reassessment of the eligible legacy result was idempotent. No communication was created by migration or assessment.

| Check | Result |
| --- | --- |
| Full backend | 922 tests passed |
| Focused LIS | 117 tests passed, including 16 C4A4C tests |
| PostgreSQL concurrency | 30 tests passed, including three C4A4C races |
| Queue and scheduling | 307 tests passed |
| Frontend | 79 tests passed |
| Static and contract checks | TypeScript, frontend build and lint, Django checks, migration drift, strict OpenAPI validation, Python compilation and Git whitespace checks passed |

## Changed files and remaining approvals

- New laboratory files: `critical_models.py`, `critical_selectors.py`, `critical_services.py`, `critical_serializers.py`, `critical_views.py`, `tests_critical.py`, `migrations/0013_critical_foundation.py` and `migrations/0014_critical_guards.py`.
- Existing laboratory files: `models.py`, `order_access.py`, `result_services.py`, `review_services.py`, `result_urls.py` and `views.py`.
- Platform files: `apps/identity/rbac.py`, `apps/identity/rbac_catalog.py` and `config/schema_enums.py`.
- Developer guides: `README.md`, `architecture.md`, `backend-guide.md`, `database-guide.md`, `api-reference.md`, `security.md`, `workflows.md`, `development-progress.md`, `known-limitations.md` and `HMS_Backend_Architecture_and_API.md`.
- References and diagrams: `reference/openapi.json`, `reference/api-operations.md`, `reference/default-role-permissions.md`, `reference/model-relationships.md`, `diagrams/model-relationships.mmd` and `diagrams/laboratory-critical-communication.mmd`.
- Generation and outputs: `tools/generate_pdfs.py`, `tools/generate_references.py`, `HMS_Developer_Guide.pdf` and `HMS_Backend_Architecture_and_API.pdf`.
- Hospital and laboratory governance still need to approve clinical critical thresholds, context matching, communication timing and preliminary results, real recipient relationships and read-back, correction notices, escalation intervals, emergency handling and any link between acknowledgment and report release.
- The synthetic adapter only records local outcomes. A future transport will need approved secure routing, a durable delivery interface, operational validation and appropriate policy. No external notifications or clinical operations are enabled.

C4A5A requires approval after the C4A4C checkpoint.
