# C4A5A laboratory report foundation

C4A5A prepares complete synthetic laboratory reports from current authorized results and renders their private A4 PDFs. It uses the existing LIS order, published catalogue, accepted specimens, independently verified result revisions and critical communication ledger. The workflow ends at internal review.

## Eligibility and immutable snapshots

A Pathologist preparing a report must have a current registration, active scoped staff role, explicit preparation permission, an enabled Laboratory module, an eligible performing department, and applicable patient access. Scope is applied before a result, report or artifact is located. The synthetic environment and verified synthetic patient provenance are rechecked by the existing order boundary.

Every result-bearing line, including each selected member of a panel, must have its latest authorized revision, complete observations, its exact verification and authorization decisions, published catalogue definitions and current accepted specimens. An empty order cannot produce a report. The MVP has no terminal exceptions or partial preparation policy. Unavailable observations and missing or ambiguous reference rules still block authorization. Preparation takes the shared order lock and records every manifest entry and the seal in the same transaction.

The report has a distinct identifier such as `LR-17-00000001`. The stable facility primary key scopes non-resetting `LIS_REPORT` in NumberSeries. Accession numbering remains separate. Once a current report exists, a different preparation command cannot duplicate it. Replacement results after specimen invalidation require fresh entry, verification and authorization before a new report version can be sealed.

The JSON snapshot preserves facility display name and code, patient display name and UHID, accession, report number and version, performing department, ordering clinician and preparation time. Each manifest line preserves test, panel and category labels, the exact catalogue and result versions, parameter labels, original literals and units, pinned range and provenance label, ruled critical flags, accepted specimen and assignment references, collection and receipt dates, and entry, verification and authorization attribution. The template renders the original unit as the reporting unit. Consent, addresses, contact details, identity documents, date of birth, sex and free-text ordering context are outside the snapshot. The read API exposes the sealed snapshot only for the current eligible version.

The critical ledger remains separate. A report pins the applicable critical notification IDs and the status seen at preparation. Current report detail also surfaces unresolved notification statuses. Missing assessment history is explicitly identified in the snapshot. Preparation never changes acknowledgment or the communication ledger. Any acknowledgment requirement for issuance is a C4A5B policy decision.

## Models and migrations

| Record | Purpose |
| --- | --- |
| LabReport | UUID report identity, one per order, with immutable facility series and report number. |
| LabReportVersion | Numbered sealed header snapshot, internal template version, preparation actor and timestamp, and optional protected specimen-invalidation reference. |
| LabReportResult | Exact protected ordered test, result revision, verification and authorization references with sealed display and provenance data. |
| LabReportArtifact | Numbered generation attempt with actor, timestamp, lease, outcome, and SHA-256 and byte length for ready artifacts. Storage identity is derived from the artifact UUID. |

`0015_report_foundation` adds the four tables. `0016_report_guards` enforces complete manifests, source relationships, immutable sealed content, artifact state transitions and atomic linkage to specimen invalidation. The guards also prevent deletion and downgrading after report evidence exists. Migrations create no reports, artifacts or permissions.

A report version is inserted with its manifest and seals before commit. Generation reserves a separate pending attempt, commits the reservation, then renders without a database transaction. A successful write is reopened and verified before a fresh scoped transaction marks the attempt ready. A known render or storage failure records a coded failed attempt. Replaying an exact command returns its recorded receipt. Each retry uses a new UUID and cannot overwrite any previous file. If custody invalidation wins the race with generation, the version remains preserved and the new artifact cannot become ready.

[Workflow diagram](diagrams/laboratory-report-foundation.mmd) · [Model relationships](diagrams/model-relationships.mmd)

## Permissions and internal API

| Permission | C4A5A default | Authority |
| --- | --- | --- |
| `laboratory.report_prepare` | Eligible NMC Pathologist | Check preparation readiness, seal an eligible report, generate or retry a private artifact. |
| `laboratory.report_internal_read` | Eligible NMC Pathologist | List scoped reports, read eligible internal snapshots, view version metadata and access the current eligible PDF. |

Scope uses the performing department and facility with the existing patient visibility rules. A separate explicit grant is required for each action. The defaults preserve customization and do not extend authority to administrative accounts or inherit it from superuser status. `laboratory.report_issue` grants are unchanged. Dissemination, issuance, amendment and withdrawal stay outside this checkpoint.

Routes below are relative to `/api/v1/laboratory/`.

| Method | Route | Contract |
| --- | --- | --- |
| GET | `reports/` | Paginated worklist with current version eligibility and artifact status. |
| GET | `orders/{order_id}/reports/` | Preparation readiness, coded blockers and expected order revision. |
| POST | `orders/{order_id}/reports/` | Seal the complete report using `expected_order_revision` and `Idempotency-Key`. |
| GET | `reports/{report_id}/` | Scoped report identity and latest version metadata. |
| GET | `reports/{report_id}/versions/` | Paginated version history. |
| GET | `report-versions/{version_id}/` | Permission-aware actions, blockers, artifact attempt and current eligible snapshot. |
| POST | `report-versions/{version_id}/generate/` | Generate or retry with `expected_version`, `expected_attempt` and `Idempotency-Key`. A current pending replay returns 202. |
| GET | `report-versions/{version_id}/pdf/` | Download verified bytes with a safe filename. |

Select `X-Department-Code` and supply `X-Facility-Code` as required by the existing resolver. The list accepts `accession`, `report_number`, `performing_department_id`, `prepared_from`, `prepared_through`, `ready` and `artifact_status`. Readiness means current report eligibility. Artifact status is independent. Date bounds are inclusive and results use bounded server-side pagination. A caller needs an updated read of the version and latest attempt before retrying a stale command. Unexpected report failures return a generic 503 without the renderer or storage exception.

A superseded or invalidated version exposes metadata to a scoped history reader and denies its PDF through the ordinary route. Any later controlled historical access to the binary needs a separate policy. The artifact can remain recorded as ready while the version is ineligible. Acknowledgment is not a prerequisite to internal generation.

## Private storage and audit

Provision `LABORATORY_REPORT_STORAGE_ROOT` as a canonical absolute directory owned by the backend service account with mode 0700, outside the repository and web-served directories. An unset, publicly located, shared or symlinked root fails closed. Files are created exclusively as mode 0600 under opaque UUID-derived names. The backend verifies file type, ownership, permissions, size and SHA-256 before sending binary bytes, and applies `Cache-Control: private, no-store`, an attachment filename, and `X-Content-Type-Options: nosniff`. The storage key never appears in an API or audit record.

An abandoned pending lease remains unavailable. An authorized retry after expiration closes the old attempt or the local operator can run `python manage.py cleanup_laboratory_report_artifacts` in the isolated synthetic environment. Cleanup visits only known failed or expired attempt identities, never a ready artifact. If the file is missing or corrupted after publication to internal storage, access fails integrity validation while the sealed evidence remains. A controlled production repair policy is still pending.

Audit covers preparation, seal creation, generation outcomes, internal viewing, download, eligibility invalidation and authorization denial. Successful mutations and their audit rows commit together. The audit payload excludes observations, uploaded or rendered content, patient identity fields, credentials and storage paths. The laboratory retains those permitted details in its protected domain. There is no generic report editor or Admin registration.

## PDF template and examples

The Carepoint template uses A4, branded local styling, a facility heading, a compact patient/order section, category and panel labels, typed result columns, reference context, and staff review attribution. Every page repeats the synthetic banner and has a page number. The template uses embedded DejaVu Sans with its bundled license. It supports the demonstrated Latin, accented and Greek glyphs. Unsupported glyphs fail generation rather than rendering empty squares. Broader script coverage, shaping for all patient-facing locales, and clinical demographic and interpretation policy require separate validation.

The renderer receives the sealed snapshot and local font assets. It escapes all display fields and has no HTML input, script evaluation, remote images or external conversion service.

- [Single test](evidence/c4a5a/single-test.pdf)
- [Multiple test panels](evidence/c4a5a/multiple-panels.pdf)
- [Multipage report, long names and observations, Unicode and long reference labels](evidence/c4a5a/multipage-unicode.pdf)

## Verification

Verification used disposable loopback PostgreSQL and synthetic records. A fresh install applied the schema and confirmed 24 laboratory tables and `btree_gist`. The populated C4A4C upgrade preserved the sealed results, specimen replacement history, independent review decisions, critical notifications and customized roles. It started with empty report tables and generated a private synthetic PDF through authenticated APIs.

| Check | Result |
| --- | --- |
| Full backend | 933 tests passed |
| Focused LIS | 128 tests passed, including 11 C4A5A tests |
| PostgreSQL concurrency | 32 tests passed, including two C4A5A races |
| Queue and scheduling | 307 tests passed |
| Frontend | 79 tests passed |
| Static and contract checks | Django checks, migration drift, strict OpenAPI, Python compilation, TypeScript, frontend build and lint, and Git whitespace passed |

All eight pages across the three synthetic PDF samples were rendered and visually inspected, including repeated headers, long observation continuations, long reference labels, text and unit alignment, the synthetic banner and page numbering. Both developer PDFs were regenerated and the C4A5A workflow, API and verification pages visually checked.

## Changed files and remaining approvals

- New laboratory files: `report_models.py`, `report_snapshot.py`, `report_storage.py`, `report_pdf.py`, `report_services.py`, `report_serializers.py`, `report_views.py`, `tests_reports.py`, `report_assets/`, `management/commands/cleanup_laboratory_report_artifacts.py`, and migrations 0015 and 0016.
- Existing laboratory files: `models.py`, `order_access.py`, `result_services.py`, `result_urls.py`, `views.py`, and `tests_critical.py`. Platform updates include `requirements.txt`, `.env.example`, settings, schema enums and the two explicit default-role entries.
- Updated C4A1, developer architecture, API, backend, database, environment, security, workflow and development guides, generated references and diagrams, PDF generation scripts, both developer guide PDFs and three synthetic evidence PDFs.
- Clinical approvals still include completeness exceptions, recipient and acknowledgment rules for issuance, patient demographics and multilingual templates, report issuance, correction, withdrawal, secure production storage and patient disclosure. Actual clinical services stay disabled.

C4A5B requires separate approval.
