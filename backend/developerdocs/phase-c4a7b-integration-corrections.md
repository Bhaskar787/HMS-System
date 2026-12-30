# C4A7B — Post-merge integration corrections

## Scope and decisions

The merge remains in progress on `bhaskar`. The existing index was preserved. Corrections are working-tree changes for review. No development database migration, RBAC synchronization, billing development or clinical laboratory activation was performed.

## Corrections

| Finding | Root cause and correction | Regression coverage |
| --- | --- | --- |
| Startup | The scheduling merge left an empty conditional and duplicate walk-in conflict logic. Removed the orphan branch, retaining the authoritative queue conflict check. | Django check, compilation, scheduling and queue suites |
| Clinical disclosure | Facility-only encounter queries exposed other doctors' records. The shared clinical scope requires an active eligible practitioner, an active Doctor assignment at the encounter department, the operation permission, and independently authorized patient access. Department-only users need an active patient grant unless they have the existing facility-wide registration read permission. Restricted and merged patients remain hidden. | `emr/tests_authorization.py`, API and Admin tests |
| Clinical writes | A facility doctor could add to another doctor's signed note. Addenda now require the treating doctor; signed notes remain immutable. Writes recheck scoped authority and patient privacy under transaction locks. Clinical Admin uses the same scoped encounter queryset. | `emr/tests_notes.py`, `emr/tests_authorization.py` |
| Queue lifecycle | Duplicate exception handlers and early returns skipped encounter opening and no-show cancellation. Same-day arrival now opens the encounter before commit; future tickets open on check-in. No-shows cancel open encounters and record audit events. Completion requires a started encounter. | `emr/tests.py`, queue and scheduling suites |
| Concurrent creation and module disabling | An absent encounter row could not be row-locked. A transaction-scoped source advisory lock serializes creation. Module flag locks serialize opening against disabling; active encounters block EMR disabling with a count only. | `emr/tests_concurrency.py`, `emr/tests_authorization.py` |
| Source integrity | The original check allowed neither source. Migration `emr.0006` requires exactly one appointment or walk-in source. Existing invalid rows must be reviewed before deployment. | `emr/tests.py`; fresh and populated PostgreSQL rehearsals |
| Merge fixtures | Incoming EMR tests used obsolete queue signatures and an obsolete foreign-key count. Updated fixtures with authorized queue scopes and explicit EMR foreign-key assertions. Updated clinical expectations to reject unrelated access. | EMR and patient suites |
| Schema and routes | Added typed EMR path converters, a history vitals schema and named encounter status enum. Removed duplicate frontend queue routes and separated the EMR route from the queue module guard. | Strict OpenAPI validation, frontend tests and build |

## Clinical policy boundaries

No new permissions or role grants were introduced. An encounter is an explicit treatment relationship only for its assigned doctor. Historical reads are limited to that doctor's authorized encounters and current patient access. Cross-author addenda are denied. Nursing, laboratory and other staff have no encounter assignment model here, so a role or department grant alone does not enable clinical note or vitals access. A future delegated care-team policy requires separate approval, assignment lifecycle, expiry and auditing.

## Transaction ordering

Clinical mutations hold shared facility, module, user, staff, assignment, permission and practitioner locks before locking the encounter's department and patient access inputs. The clinical service locks the encounter for changes. Encounter creation holds a shared EMR module flag lock, then a source-specific advisory transaction lock and encounter row lock. Module disabling takes the exclusive flag lock before counting active encounters. Source workflows retain their existing scheduling and queue locks.

## EMR and LIS boundary

The LIS order contract still uses synthetic text references and isolated environment gates. There is no approved real encounter-to-order foreign key or complete treating-doctor report access contract. No orders were duplicated, and no real instruments or clinical laboratory operation were enabled. Approval is needed for encounter-linked ordering, ordering identity, idempotency, critical acknowledgment, report access and release, and billing integration. Encounter completion remains independent of laboratory result authorization.

## Deployment considerations

Run `python manage.py migrate --plan` against the intended environment before any separately approved migration. Check existing encounter rows for missing or dual sources before applying 0006. The new constraint intentionally rejects invalid rows; no automatic data repair is supplied. Keep development and production clinical laboratory operation disabled until policy and integration approval. Do not synchronize customized grants implicitly.

## Verification

See the final results below.

| Check | Final result |
| --- | --- |
| Full backend regression | 1,077 passed, exit 0 |
| Focused EMR, queue, scheduling, portal and laboratory | 693 passed, exit 0 |
| Focused portal and EMR | 201 passed, exit 0 |
| Clinical authorization and PostgreSQL concurrency | 5 authorization tests and 2 concurrency tests passed in focused runs |
| Frontend | 81 passed; build, TypeScript and lint passed |
| Django checks / migration drift | Passed / no changes detected |
| Strict OpenAPI | Passed with zero warnings |
| Python compilation | Passed |
| Fresh PostgreSQL migration | Passed |
| Populated upgrade | Passed with synthetic facility, department and encounter; btree_gist present |
| Working-tree and combined HEAD whitespace checks | Passed |
| Staged whitespace check | Still fails on the original staged blobs. Working-tree whitespace has been corrected; the index was intentionally preserved. Review and stage the corrections before rechecking. |

The first diagnostic attempt inherited local OTP settings and produced unrelated portal failures. The successful runs explicitly cleared local OTP settings and used distinct disposable PostgreSQL databases. No real SMS or instrument service was used. Automated verification does not replace clinical acceptance testing.
