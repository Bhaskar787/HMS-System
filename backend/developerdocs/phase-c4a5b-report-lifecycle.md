# C4A5B synthetic laboratory report lifecycle

C4A5B extends the C4A5A sealed-report foundation with synthetic issuance, exact-version disclosure clearance, amendment registration, withdrawal, and protected lifecycle history. The laboratory remains isolated to synthetic development and testing. The Doctor's workspace and the patient portal gain no publication, read or download routes in this phase.

## Lifecycle and eligibility

| Command | Requirement and effect |
| --- | --- |
| Issue | The exact current sealed version must contain a complete eligible authorized manifest. Current patient and performing-department access, accepted specimen lineage, independent verification and authorization, and the ready PDF's size and SHA-256 are rechecked. The decision records who issued which artifact and version, the synthetic reason, and when. |
| Clear disclosure | An explicitly authorized Pathologist records clearance for the exact latest issued version and its issued artifact. The service rechecks current integrity and synthetic critical obligations. The clearance is a protected decision for future portal work. |
| Register amendment | A newer current sealed report version must contain fresh independently authorized results and differ from the previous issue's manifest. Registration binds the exact preceding issue. A separate issue command is required for the replacement. |
| Withdraw | An eligible Pathologist previews the exact latest issue with a reason and consumes a short-lived, state-bound confirmation. Withdrawal revokes ordinary access and clearance. A specimen-invalidated issue can still be formally withdrawn. |
| Invalidate | Specimen disposition retains the immutable artifact, manifest, and decisions. Its transaction appends exact specimen-event evidence and disables ordinary access and effective clearance. |

A later issue of a registered amendment supersedes the previous issue in the projection. The previous version, original file, decisions, and notification history remain immutable. The new version starts without disclosure clearance. A previous invalidation or withdrawal remains independently visible in the protected history. C4A5A still requires changed, freshly authorized results before resealing a previously invalidated report. Metadata-only amendments and replacement of a corrupt ready artifact need a separate policy.

## Synthetic critical-result gate

Issuance and disclosure clearance require resolution of the current pinned critical assessments. Numeric and coded observations with missing, unavailable or ambiguous critical assessments remain blocked. Text observations have no applicable critical catalogue rule. A matched observation needs its exact synthetic communication and acknowledgment history. An acknowledged alert on an earlier revision satisfies no obligation on a replacement. If an earlier critical result was communicated and the replacement falls within limits, the replacement remains blocked pending a correction-notice policy. The workflow adds no notification, acknowledgment, deadline or escalation action.

This gate is authorized for synthetic verification. Clinical timing, correction notices, recipient policy and the applicability of an acknowledgment condition to real release remain subject to hospital approval.

## Permissions and protected history

These are the C4A1 lifecycle grants. Defaults apply to eligible NMC Pathologists under explicit role synchronization. Existing customized roles remain authoritative.

| Permission | Scope and authority |
| --- | --- |
| `laboratory.report_issue` | Issue the exact current eligible synthetic version. |
| `laboratory.report_disclose` | Record exact-version synthetic disclosure clearance. |
| `laboratory.report_amend` | Register a fresh amendment or preview and confirm a withdrawal. |
| `laboratory.report_history` | Read scoped, protected publication decisions without archived binary access. |

The C4A5A `report_prepare` and `report_internal_read` grants retain their existing authorities. A Pathologist with internal read may see current lifecycle status, and a Pathologist with one of the lifecycle grants may read scoped lifecycle metadata. Detailed decision history requires the separate history grant. Facility, performing department, current professional registration, active role, laboratory module and patient visibility are rechecked. Administrator privileges and the superuser flag confer no report authority on their own.

## Transactional and storage integrity

Migrations `0017_report_publication` and `0018_publication_guards` add an append-only publication ledger with protected report, version, artifact, predecessor, reviewer and specimen-event references. The per-report sequence has unique transitions, and command keys are unique per actor. Current issue and clearance are projections of exact decisions and current eligibility. Historical disclosure is retained when effective clearance is revoked. Existing sealed versions and ready artifacts remain unchanged during upgrade.

Mutations use the shared laboratory authorization and order lock before the version, so issue, disclosure, amendment, withdrawal and specimen invalidation serialize. Every mutation compares the expected version and lifecycle sequence. Withdrawal consumes the existing five-minute confirmation in the same transaction as its decision and audit event. The confirmation binds the actor, facility, performing department, exact version, lifecycle sequence and reason. A later change requires another preview. The private binary is integrity-checked before issuing, before clearing disclosure, and on every ordinary download. Withdrawal and invalidation can proceed without a readable PDF so an unsafe artifact cannot remain accessible because of storage failure.

Issue, clearance, amendment, withdrawal and invalidation audit with protected business events atomically. General audit metadata contains action codes, report/version/decision references, sequence and approved reason codes. Observations, patient details, confirmation tokens, file locations and PDF bytes stay out of the general audit payload. The phase does not re-render any report or overwrite any previous artifact.

## Staff API

Routes are relative to `/api/v1/laboratory/`. Supply the existing staff facility header when needed and the authorized performing department header.

| Method | Route | Operation |
| --- | --- | --- |
| GET | `report-versions/{id}/lifecycle/` | State, latest issue, sequence, current clearance, available actions and coded blockers. |
| GET | `reports/{id}/lifecycle-history/` | Paginated append-only decision history, newest first. |
| POST | `report-versions/{id}/issue/` | Issue the exact sealed version using `synthetic_issue`. |
| POST | `report-versions/{id}/disclose-to-portal/` | Record staff-only clearance using `synthetic_disclosure_review`. |
| POST | `reports/{id}/amendments/` | Register a newer eligible `version_id` using `synthetic_correction`. |
| POST | `report-versions/{id}/withdraw/preview/` | Obtain a confirmation using `synthetic_safety_hold` or `synthetic_identity_hold`. |
| POST | `report-versions/{id}/withdraw/` | Confirm the exact withdrawal with the same reason, `confirmation` and `confirmed: true`. |

Each POST takes `expected_version` and `expected_sequence`. Written decisions also require `Idempotency-Key`. An exact replay returns the original receipt after current scope checks. A replay never grants current PDF access or reapplies a historical clearance. A changed replay or stale sequence returns 409. Validation errors return 400, unauthorized operations 403 and out-of-scope objects 404. Report service failures use sanitized errors. Responses are private and use `no-store`. The existing version detail includes lifecycle metadata and suppresses the snapshot once ordinary eligibility is lost.

## Verification

Verification used disposable loopback PostgreSQL and synthetic patients and files. A fresh installation applied every migration and confirmed 25 laboratory tables and `btree_gist`. The populated C4A5A upgrade preserved the sealed version, exact ready PDF bytes, review and critical history, and customized grants. The legacy version could be issued only after synthetic acknowledgment and remained without disclosure clearance.

| Check | Result |
| --- | --- |
| Full backend | 947 tests passed |
| Focused LIS | 142 tests passed, including 14 C4A5B tests |
| PostgreSQL concurrency | 36 tests passed, including four C4A5B races |
| Queue and scheduling | 307 tests passed |
| Frontend | 79 tests passed |
| Static and contract checks | Django checks, migration drift, strict OpenAPI, Python compilation, TypeScript, frontend build and lint, and Git whitespace checks passed |

## Changed files and approval boundary

- Added `publication_models.py`, `publication_selectors.py`, `publication_services.py`, `publication_serializers.py`, `publication_views.py`, `tests_publication.py` and migrations 0017 and 0018.
- Extended the laboratory report services, serializers, views, scope definitions and route table. Updated explicit RBAC catalog entries, schema enum registration, generated API/RBAC/model references and the developer Markdown guides.
- The consolidated developer PDFs are intentionally deferred until the C4A5 milestone is complete. The C4A5A renderer, sample PDFs and historical artifacts were not changed.
- Clinical activation, real escalation and notifications, controlled historical artifact retrieval, production recovery of corrupt ready artifacts, and portal disclosure delivery require later approval. C4A5C remains outside this checkpoint.
