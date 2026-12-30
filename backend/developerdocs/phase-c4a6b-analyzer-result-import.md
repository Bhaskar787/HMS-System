# C4A6B analyzer mapping, review and controlled result import

C4A6B builds on the C4A6A synthetic analyzer intake checkpoint. The immutable transport record stays separate from clinical validation, staff review and result entry.

## Permissions

| Action | Required authority |
|---|---|
| Draft exact mapping configuration | `analyzers.configure`, default Hospital administrator |
| Activate a mapped profile | `analyzers.approve_profile`, default Pathologist, with current professional registration and no contribution to the draft |
| Review receipts and validation history | `analyzers.review`, default Lab technologist and Pathologist, plus scoped laboratory worklist authority and current professional eligibility |
| Import validated observations | Review authority plus `laboratory.result_enter`, current technologist registration, work ownership and applicable patient access |

Both modules must be active in the selected facility and performing department. The server checks explicit grants and current assignments. The narrower patient scope applies when the relevant grants differ. Existing customized RBAC grants are preserved by `sync_rbac`. Broad analyzer permissions and superuser status confer no authority. The inbox returns opaque references, coded outcomes and typed observations for eligible matches. It does not return encrypted payloads, raw envelopes, barcodes or external identifiers.

## Mapping and matching

A mapping relates an exact instrument test code and unit label to one parameter and unit from a published catalogue version in the device's facility and performing laboratory. The map pins the unit already associated with the parameter. There is no unit conversion. Duplicate instrument codes, mismatched units, unpublished versions and cross-department definitions are rejected. Omitting mappings from a new draft preserves the previous mapping definitions in the new immutable snapshot. An explicit empty list clears them. Independent approval activates the exact revision.

The C4A6A synthetic v1 envelope is unchanged. A matchable `specimen_reference` consists of `SIM-` followed by the exact 24-character uppercase LIS barcode. The prefix identifies the synthetic wire representation. Matching checks current scoped orders, accepted specimens, an unambiguous assignment and the exact pinned test revision. Missing mappings, incorrect units, unavailable or ambiguous assignments, malformed observations, stale profiles and inaccessible specimens are quarantined. Unmatched receipts remain metadata-only. A new validation attempt preserves earlier outcomes. A message received under an older profile is not silently reinterpreted after a profile change.

## API and staff workflow

All paths below are under `/api/v1/laboratory/`. Staff use the existing JWT, facility and performing-department headers.

| Method and resource | Contract |
|---|---|
| POST `instruments/{instrument_id}/profiles/` | Optional `mappings` with `instrument_test_code`, `instrument_unit`, `test_version_id`, `parameter_id` and nullable `unit_id`. |
| GET `analyzers/inbox/` | Paginated receipt metadata with optional exact `instrument_id` and status filters. |
| GET `analyzers/inbox/{message_id}/` | Current review, coded blocker, scoped typed candidates and currently eligible working targets. |
| GET, POST `analyzers/inbox/{message_id}/reviews/` | Paginated history or a new validation attempt using `expected_review`. |
| POST `analyzers/inbox/{message_id}/import/` | Import the latest validated attempt using `expected_review` and one target per validated order item. Each target specifies the order item ID, result ID and expected result revision. Returns the resulting working revisions. |

Carepoint's Laboratory workspace includes the permission-aware Analyzer Inbox. Eligible reviewers can validate a receipt and inspect its history. The import action appears when the API returns working targets. The result editor retains imported observations during manual edits to other parameters, and the review workspace identifies analyzer-imported observations.

## Provenance and concurrency

Import claims the whole validated message in one transaction. The service rechecks the approved profile, specimen, current assignment, grants, professional eligibility, patient access, result ownership and revisions. It uses the existing laboratory and result locks to serialize against invalidation. A unique import record prevents duplicate promotion. Each imported observation links to its exact candidate, wire position, input message, device, profile, mapping and specimen assignment. Earlier observation generations remain immutable. A conflicting occupied parameter, changed revision, failed match or sealed result causes the whole import to fail. Non-conflicting manual observations are retained. Security audits commit with result changes and contain opaque local references and counts.

Migrations `0021_analyzer_mapping` and `0022_analyzer_mapping_guards` add immutable profile mappings. Migrations `0023_analyzer_result_import` and `0024_analyzer_result_import_guards` add review attempts, candidates, unique imports and observation provenance. Import writes an observation generation on a pre-existing working result. Existing submission, independent verification and Pathologist authorization still apply.

## Verification

| Suite | Passed |
|---|---:|
| Full Django backend | 984 |
| LIS and patient portal | 293 |
| Focused analyzer, mapping and import | 26 |
| PostgreSQL laboratory concurrency | 41 |
| Queue and scheduling | 307 |
| Frontend | 81 |

Fresh PostgreSQL migration verified 35 laboratory tables. The populated C4A6A upgrade retained the prior encrypted receipt and events, clinical result and publication records, private report bytes and customized grants. The full suite completed with normal Django test-database teardown and a successful exit. Checks also passed for Django configuration, migration drift, strict OpenAPI, TypeScript, lint, production build and Git diff.

A local Chromium smoke test used actual staff sign-in with a synthetic account. It validated an analyzer receipt, explicitly imported the mapped observation, and verified that the Worklist identified the imported value and retained the normal submission control.

## Limitations and approvals

Only the isolated synthetic v1 interface is supported. A stale-profile message requires a fresh synthetic delivery under the active approved profile. Raw payload export, selective partial import, vendor protocols, automatic authorization and report release remain outside C4A6B. Real equipment, clinical activation, retention policy and vendor interface approval remain outstanding. Consolidated developer PDFs are deferred until C4A6C.
