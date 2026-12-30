# C4A7A — Post-merge integration audit

## Decision

**Not ready to commit, migrate the development database, or start clinical manual testing.** The staged merge currently has a Python syntax error and the incoming clinical endpoints lack sufficient treatment-scope authorization. Keep clinical operations and real instruments disabled. This audit changes documentation only. No application fixes or permission changes were made.

## Merge integrity

- Branch `bhaskar`, HEAD `3beb0ad`, MERGE_HEAD `2fef706`. The merge is still in progress. The paused implementation remains separately backed up at `backup-bhaskar-c3a4` (`720b42b`).
- Before this report, 44 changes were staged and there were no unstaged source changes or unmerged paths. No conflict markers were found. The staged EMR app matches the incoming parent. The old `apps.clinical` implementation was not introduced into tracked source; ignored bytecode is not source.
- The merge retains the LIS implementation from the first parent and adds the incoming `apps.emr` app. Compare both parents when reviewing shared scheduling, queue, settings, URL and RBAC files. No staging, reset, merge completion or commit was performed.
- Unstaged whitespace check passes; staged whitespace check reports 119 diagnostic lines. Resolve whitespace only after approval and rerun both checks.

## Critical findings

1. **Application cannot start.** `apps/scheduling/services.py:365` has an empty `if conflict == "walk_in":` block. Django imports fail with IndentationError. Both parents contain valid logic. Restore the intended single conflict check after reviewing both parents.
2. **Clinical confidentiality.** `apps/emr/views.py:_queryset`, `_encounter`, and `history` use `selectors.visible_encounters` scoped to facility only. A synthetic department-A nurse could retrieve department-B encounter detail, notes and history in the diagnostic copy. Existing patient grants, restricted/merged protections and treatment relationships must be independently enforced. Do not grant unrestricted directory access to solve this.
3. **Clinical mutation authorization.** `apps/emr/views.py:add_addendum` and `apps/emr/services.py:add_addendum` permit a doctor from another department to append to a signed encounter; the synthetic probe returned 201. Vitals writes likewise lack encounter-specific scope checks. Require approved treating-practitioner or explicitly authorized clinical scope and independently validate it in transactional services. Do not infer access from role name alone.

## High findings

- `apps/queue/services.py` ticket issuance has a return before encounter creation and duplicated exception handlers. Same-day issuance does not open the encounter as intended. The no-show function returns before its encounter-cancellation block. Restore a single transactional flow and test failure rollback, same-day and future tickets, cancellation and no-show.
- `apps/emr/services.py:open_encounter` does not coordinate with module disabling. Existing module configuration can disable EMR while active encounters remain; completion can also create an encounter for a legacy visit. Agree the lifecycle policy and consistent lock ordering before implementing dependency checks. Do not automatically sign or cancel encounters.
- `apps/emr/models.py` source check permits both appointment and walk-in references to be null. The service rejects this, but the database does not. Review an exactly-one-source constraint and existing data before proposing a migration.
- EMR notes, vitals, diagnoses and prescriptions do not consistently record success audit events in the same transaction as the mutation. Review service-level auditing and atomicity, and verify lifecycle/ownership checks under concurrent requests.

## Medium findings

- EMR and LIS coexist but do not form an authorized end-to-end clinical workflow. LIS order references are text fields, not an enforced encounter relationship. Existing order paths are explicitly synthetic (`apps/laboratory/order_access.py`, `order_models.py`); no production encounter-linked order or treating-doctor historical report contract is established. Do not remove synthetic gates. Approve facility, patient, practitioner, encounter and order identity validation, idempotency and cancellation policy first.
- Laboratory specimen, bench, review, critical notification, authorization, report publication and analyzer workflows are distinct from encounter completion. A doctor critical acknowledgment permission exists, but clinical assignment and report access must be reviewed before enabling real use. Portal report publication must retain ownership, consent and release checks.
- Review active staff, practitioner eligibility, department access and facility-wide role rules for every EMR read/write. The current catalog grants `emr.read` to several clinical roles, including nurse and laboratory roles. Catalog permissions alone do not establish treatment relationships. Preserve customized grants and require approval for any changes.
- Module defaults in `apps/core/catalog.py` and `apps/core/modules.py` may enable P1 modules by default. Lab/analyzer synthetic gates remain separate. Confirm actual local settings and approved disable policy before startup; no database settings were changed.
- EMR frontend visit workspace, clinical panels and queue/scheduling links are present. LIS and analyzer workspaces and portal reports are separate. Route visibility cannot replace backend scope. No live browser acceptance or real instrument connection was performed.

## Low / documentation

- Strict OpenAPI validation on the diagnostic copy reports warnings about EMR path parameter typing, latest-vitals schema typing and enum naming. Resolve after code review.
- Existing API references, architecture diagrams, developer PDFs and workflow guides do not fully describe the merged EMR/LIS boundaries. Regenerate only after fixes and policy approval. Review the actual API response contracts and UI states with the clinical owner.

## Database and migration review

EMR migrations 0001–0005 and LIS migrations 0001–0024 are separate app graphs. No migration-number conflict or cycle was found in the diagnostic migration run. PostgreSQL `btree_gist` was present. Fresh migration and an upgrade rehearsal with synthetic facility/department rows succeeded in a disposable database after the syntax correction **in a temporary copy only**. This is not proof of compatibility with populated production-like clinical, token or patient data. Rehearse on a sanitized representative snapshot before deployment. No migration was applied to `hms_db`.

## Workflow and security boundaries

Registration → appointment/walk-in → arrival → encounter → consultation → laboratory order → specimen → result → verification/authorization → published report → authorized clinical or patient access is the intended flow. The encounter-to-order and treating-doctor report-access steps remain incomplete. Clinical report correction/versioning and critical acknowledgment need explicit integration contracts. Administrative privileges and Django superuser status must not bypass clinical privacy. Retain patient merge, portal ownership, consent, appointment and queue protections.

## Verification

Checks on the actual working tree and on the diagnostic copy are distinguished below. The temporary copy contained only a minimal syntax repair to scheduling and was connected to an isolated local PostgreSQL cluster. No business fix was applied to the repository.

| Check | Result |
| --- | --- |
| Original Django startup / system check / migration drift / strict schema | Failed at import with IndentationError; no successful original-tree backend run |
| Original Python compilation | Failed, scheduling/services.py |
| Original full and focused backend tests | Blocked at import |
| Diagnostic Django checks / migration drift | Passed / no drift |
| Diagnostic full backend suite | 1,069 run, 998 passed, 1 failure, 70 errors; exit 1 |
| Diagnostic focused EMR, LIS, portal, queue and scheduling suite | 685 run, 615 passed, 70 errors; exit 1 |
| Diagnostic strict OpenAPI | Failed, 15 warnings (3 unique), 0 errors |
| Fresh / populated synthetic upgrade migration rehearsal | Passed in diagnostic copy |
| Frontend tests | 81 passed, 0 failed |
| Frontend lint / TypeScript and production build | Passed |
| Unstaged git diff --check | Passed |
| Staged git diff --check | Failed, 119 diagnostic lines |

All 70 test errors are the EMR fixture calling `queue.issue_ticket` without the required keyword-only `scope` (`apps/emr/tests.py:54`). The patient foreign-key test expected 20 references and found 21 after EMR was added (`apps/patients/tests.py:196`). Review the extra foreign key and update the assertion to check the intended constraints, not merely a count. The successful final diagnostic test database teardown completed. An earlier concurrent diagnostic attempt collided on its test database name and failed during migration; the final full run used its own database.

## Recommended sequence

1. Review the merge with both module owners. Repair the scheduling syntax and queue control flow, with focused regression tests.
2. Obtain clinical policy approval for encounter reads, historical access, treatment ownership, restricted patients, notes, addenda, vitals, prescribing and encounter completion. Enforce scope in services and API, and test cross-department and stale-session requests.
3. Agree EMR/LIS identity, order and report contracts, independent result authorization and critical acknowledgment. Keep synthetic analyzer and lab gates intact. Decide the EMR module-disable dependency and lock ordering.
4. Correct fixtures and constraint tests, resolve schema warnings and staged whitespace. Rerun all checks with distinct disposable database names and normal teardown. Review custom RBAC grants and do not synchronize permissions automatically.
5. Only after approval and successful regression, back up and rehearse against a sanitized representative database. For an approved environment use `python manage.py showmigrations --plan` and `python manage.py migrate --plan` first. Apply `python manage.py migrate` and run the approved RBAC synchronization only as a separately authorized deployment step. Start `python manage.py runserver 127.0.0.1:8001` and `pnpm dev` only after readiness checks. Keep clinical operation and real instrument connections disabled until separately approved.

No billing work, clinical policy changes, development database migrations, commits or pushes were performed. The report is intentionally unstaged.

### Integration review details

- Compared with incoming `2fef706`, `identity/rbac_catalog.py` retains LIS catalogue, order, specimen, result, report and analyzer actions and the hospital administrator's `queue.read` default. These differ from the incoming EMR catalogue. Compared with `3beb0ad`, the LIS definitions remain and the incoming EMR role defaults become applicable. Existing customized database grants were not synchronized or inspected in the development database.
- `emr/services.py` uses source-specific encounter lookup and facility numbering. Its row locks do not by themselves establish a treatment relationship or serialize module disabling. Review source, module, encounter and audit lock ordering together with scheduling and queue before adding further locks.
- `emr/models.py` and migrations define encounter, vitals, notes, prescriptions and diagnoses. `laboratory/order_models.py` retains synthetic text references. The LIS result, critical, publication and analyzer models have their own guards and lifecycle migrations. Preserve those guards during integration.
- Frontend routes include the visit workspace and clinical panels, queue and appointment entry points, laboratory/analyzer workspaces and portal reports. The production bundle and lint passed. Browser behavior, navigation under real role contexts, and loading/error/empty states remain manual acceptance items after backend repair.
- Portal lab report routes are separate from staff endpoints. Report access must remain gated by patient ownership, consent, release and synthetic-environment restrictions. The lab order interface must not infer clinical authorization from a patient ID or from a successful queue action.
- The diagnostic full run exited nonzero despite completing teardown. Its passing tests do not establish that all workflows are safe. In particular the synthetic authorization probes above remain reproducible until fixes are approved and verified.

## C4A7B follow-up

Targeted corrections are documented in [C4A7B](phase-c4a7b-integration-corrections.md). The findings above describe the original staged merge. The working-tree corrections have not been staged or committed. Clinical laboratory ordering, cross-author access and billing remain subject to separate approval.

The C4A7B follow-up verified the corrected working tree with 1,077 backend tests and 81 frontend tests. The original staged blobs still contain whitespace warnings. See the correction report for the remaining clinical policy and deployment limitations.
