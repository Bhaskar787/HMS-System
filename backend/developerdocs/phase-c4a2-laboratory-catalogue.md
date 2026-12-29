# Phase C4A2 — Laboratory catalogue foundation

C4A2 implements the approved catalogue portion of the [C4A1 architecture](phase-c4a1-lis-architecture-design.md) in the `bhaskar-lis` worktree. Verification uses synthetic data and disposable PostgreSQL databases. The starting application checkpoint was `072541a`.

## Readiness and local setup

The existing `laboratory` module flag controls catalogue access. Authorized staff with an explicit catalogue read grant can inspect readiness when the module is disabled. The readiness response contains three independent facts.

| Field | Meaning |
| --- | --- |
| `state` | `module_disabled`, `configuration_available` while the catalogue has no currently effective version in scope, or `catalogue_approved` when an effective approved definition is available in an eligible performing lab. |
| `operationally_approved` | The selected facility appears in the separately governed operational approval setting. The setting is empty by default. |
| `clinical_operations_available` | Always false in C4A2. Neither readiness configuration nor publication enables any clinical workflow. |

Set `LABORATORY_PERFORMING_DEPARTMENTS` only in an approved local configuration. It is a comma-separated list of exact `facility:department` pairs, such as `SYNTH:LAB` for a disposable fixture. The department must be active, clinical and in the selected facility. Setting changes affect current catalogue selection. History remains available through scoped reads. Leave `LABORATORY_OPERATIONALLY_APPROVED_FACILITIES` empty for development. Recording an approval in that list does not provide an activation interface in this phase.

Use an isolated workspace environment with backend dependencies from `requirements.txt`, a fresh local PostgreSQL target and the normal Django secret/field configuration from [Environment](environment.md). PostgreSQL needs the `btree_gist` extension for the exclusion constraint. The migration installs it when the database role has authority. An administrator can provision the extension first in an approved target. Run the usual migration and explicit RBAC sync commands against the disposable target after verifying its name and connection. C4A2 migrations contain no RBAC data seeding. On an authorized deployment, RBAC sync adds action definitions and reconciles uncustomized roles. Customized role sets require explicit scoped review. The C4A2 rehearsal applied neither migrations nor RBAC sync to `hms_db`.

The new worktree started without its own virtual environment or installed frontend dependencies. Verification reused the existing Python interpreter with bytecode writes disabled and ran frontend dependencies from a local copy. Migration and catalogue tests ran through a private Unix socket in a disposable PostgreSQL cluster. The existing synthetic portal OTP regression requires loopback TCP and an isolated database name beginning with `hms_otp_dev_`, so the full verification used a second disposable cluster with password authentication bound to loopback. The sandbox required approval to start and connect to those clusters. No real credentials or database files were copied into the LIS repository.

## Implemented schema

All eight models use UUID primary keys and audit timestamps/actors. Clinical relationships use protected foreign keys.

| Model | Relationships and invariants |
| --- | --- |
| `LabCategory`, `LabUnit` | Facility and canonical code. Category carries a display name. Unit carries a symbol and optional standardized code reviewed at definition publication. Their revision protects updates before first reference. A referenced category or unit requires a new code for a semantic change. |
| `LabTest`, `LabTestVersion` | Permanent facility test code and individual/panel kind. A version pins its category, performing department and definition snapshot. It records a per-test serial number, optimistic revision, draft contributors, publication actor/time and effective window, and separate retirement actor/time/reason. |
| `LabPanelMember` | Parent panel version and pinned published individual version. Unique member test and position within the panel. Member has required or optional status and inherits the same performing lab. |
| `LabParameter` | Individual version, stable within-definition code, name, position, required flag, optional unit, decimal precision or distinct normalized qualitative codes. Text is supported for result definitions. Decimal and coded definitions support reference rules. |
| `LabSpecimenRequirement` | Individual version and requirement code, configured specimen and container codes, applicable method, controlled-length instructions and required flag. The codes are stored in the version, so an external master change cannot alter past definitions. |
| `LabReferenceRule` | Owning version, its parameter and specimen requirement, unit, method, kind, effective dates, bounds with inclusion flags or allowed qualitative values, provenance and publication approval attribution. Reference and critical rules are distinct. |

Codes are trimmed, normalized to uppercase and validated as ASCII letters, digits, underscores or hyphens. Category, unit and test uniqueness is facility-specific. Category/unit codes and test codes cannot be renamed. Performing eligibility uses existing Department plus the configured allowlist. No additional section, specimen type or container master tables are introduced. Reassess shared specimen vocabularies when order and collection contracts have concrete reuse needs. [ER diagram](diagrams/model-relationships.mmd), [Relationship reference](reference/model-relationships.md).

## Catalogue lifecycle

1. Create a permanent test and its first draft together, or create a new numbered draft for an existing test. Submit the complete definition snapshot for an edit with the current `expected_revision`. Editing replaces draft children atomically and records every contributor.
2. The service validates local references, routing, parameter shapes, requirements and rule structure. Initial rules use exact parameter, specimen type, method, unit and rule kind. Overlapping dates for the same applicable context are rejected. Bounds require a valid order and a nonempty interval. Coded rules use a subset of configured values. No inference, automatic interpretation, approved medical reference values or unit conversion rules are bundled.
3. Publish with an effective start on or after the current HMS local date and an optional exclusive end. A current or future published definition cannot overlap another published version of the same test. Publication pins and approves its reference rules in the same transaction. An individual requires parameters and at least one required specimen. A panel requires at least one required member. Each selected member must be a distinct published individual test in the same performing lab and cover the entire panel period. Panel members keep their own parameters and sample requirements.
4. Retire using an effective end and a coded reason. Retirement shortens the selection period and preserves the version, children and approvals. A future publication can be withdrawn from selection by ending it at the scheduled start. Retire or shorten affected panels before shortening a pinned member period. The historical representation keeps the exact published version and child definitions.
5. During a later order phase, resolve the requested version for the approved order context. Expand required and selected optional flat-panel members using the pinned IDs and preserve the exact panel, member versions and selected options on the LIS order. Recheck member eligibility and route under the order transaction.

The `btree_gist` exclusion constraint protects effective periods at the database boundary. Check and unique constraints enforce canonical codes, per-test version identity, per-version positions, valid dates and field shape. Database triggers protect published rows and their children from direct ORM changes. They also check facility and parent relationships and freeze dependent master semantics. Full activation eligibility, reference overlap and retirement dependencies are validated by the services. Access to privileged or direct database writes must remain restricted.

Catalogue mutations serialize on the configured facility's laboratory flag. The service matches the shared identity lifecycle locking order for practitioner and facility, then rechecks active staff, account session and applicable grants. The performing department is locked for definition routing changes and publication. Strong constraints and the shared mutex protect against overlapping publication. Mandatory `SecurityAuditEvent` writes commit with the affected row and carry action, version/revision or coded retirement reason. Denials use a safe route reference. Clinical rule values and free-text provenance stay in catalogue storage.

## Permission matrix

| Role | Read | Configure | Approve and retire |
| --- | --- | --- | --- |
| Hospital administrator | Yes | Facility-wide | — |
| Doctor | Yes | — | — |
| Nurse | Yes | — | — |
| Lab technologist | Yes | — | — |
| Pathologist | Yes | — | Facility-wide and clinically eligible |
| Other roles | By separately approved explicit grant | By separately approved explicit grant | Pathologist assignment still required |

The table represents default grants. `laboratory.catalog_read`, `laboratory.catalog_configure` and `laboratory.catalog_approve` are independent. Each requires active staff and a live scoped assignment. Department-only catalogue read filters definitions to the assigned lab. The staff home department supplies no authorization. Facility category/unit reads provide lookup values for catalogue definitions. Draft reading requires facility-wide configuration or eligible approval authority. Publication and retirement require the approval grant on a facility-wide Pathologist assignment and active staff with a nonblank NMC practitioner registration. A recorded expiry must be current. Publication rejects all identities who contributed to that version. Ordinary delegation cannot assign or manage roles holding catalogue configuration or approval. Django superuser and broad laboratory permissions supply no catalogue authority.

## API contract

All paths are under `/api/v1/laboratory/catalogue/`. Use staff JWT, the standard `X-Facility-Code` context and optional read narrowing through `X-Department-Code`. Lists return `count`, `next`, `previous` and `results`, with 20 rows by default and 100 maximum. Authenticated readiness allows an explicit read even when the module is disabled.

| Method and path | Behavior |
| --- | --- |
| GET `/` | List effective definitions by default. Optional `scope=history` includes scheduled, ended and retired publications. `scope=drafts` requires configuration or eligible approval. Filters include `code` and `category_id`. |
| GET `readiness/` | Return the configuration and clinical availability indicators. |
| GET or POST `categories/`, `units/` | List facility masters or create a normalized code and definition. |
| PATCH `categories/{id}/`, `units/{id}/` | Update unreferenced display or mapping fields using `expected_revision`. |
| POST `tests/` | Create a stable test code and first draft with a nested definition. |
| GET or POST `tests/{test_id}/versions/` | List scoped published history or submit a new full draft snapshot. |
| GET or PATCH `versions/{id}/` | Read a scoped definition or replace the complete draft snapshot with `expected_revision`. |
| POST `versions/{id}/publish/` | Publish an exact draft revision and specify its effective date window. |
| POST `versions/{id}/retire/` | Retire a publication with expected revision, exclusive end and coded reason. |

Lifecycle fields are server-owned. Unknown input fields are rejected. Expected outcomes include 400 for invalid configuration, 401 for invalid staff authentication, 403 for denied action, 404 for an invisible version, and 409 for stale revisions, duplicate codes or incompatible lifecycle state. The checked-in OpenAPI contract lists request bodies, responses and pagination. `PATCH` on a draft is a full snapshot replacement. Category and unit edits carry the complete set of editable display fields. [API contract](reference/openapi.json), [Operation index](reference/api-operations.md).

## Verification and remaining approvals

| Check | Result |
| --- | --- |
| Full backend | 823 tests passed on the isolated loopback PostgreSQL cluster. |
| Focused backend | 18 synthetic catalogue tests, including racing PostgreSQL publication, passed. |
| Queue and scheduling | 307 tests passed. |
| Frontend regression | 79 tests passed. TypeScript, production build and lint passed. |
| PostgreSQL migrations | Fresh install and upgrade from a migrated `072541a` archive passed. Upgrade preserved the existing module flag, broad grants and a customized Doctor role through disposable RBAC sync. Eight LIS tables verified. No migration drift. |
| Static verification | Django system checks, strict OpenAPI validation, Python compilation and whitespace checks passed. |

The initial socket-only full run failed the existing synthetic portal OTP environment guard. The loopback rerun used the documented isolated database naming convention and passed.

The hospital must approve its catalogue, terminology, method/specimen policies,
standardized unit mappings, reference and critical configurations and operational
authority before any clinical rollout. C4A3 is a separate phase for order
intake, accession allocation and specimen tracking. Its entry decision should
confirm the order-source contract, numbering policy, patient authorization,
label identity and recollection rules. C4A2 exposes catalogue operations only.


## Changed files

- `backend/apps/laboratory/` contains the app registration, models, two migrations, authorization, selectors, mutation services, serializers, views, routes and tests.
- `backend/apps/identity/{delegation,rbac,rbac_catalog}.py` contains the approved catalogue actions, default grants and delegation protections.
- `backend/config/{settings,urls,schema_enums}.py` and `backend/.env.example` add module registration, routing and configuration.
- The developer documentation includes this phase record and updates to architecture, backend and database guidance, API and security guidance, progress, limitations and the index.
- The regenerated artifacts include the model and system diagrams, OpenAPI and its operation index, model and role references, and both developer PDFs. Their generator updates describe the catalogue and its access requirements.

The C4A1 design document predates the C4A2 implementation in this worktree.
