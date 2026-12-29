# C4A5C patient portal laboratory reports

The Carepoint patient portal exposes My Reports for controlled synthetic testing. Preparation, verification, authorization, issuance and disclosure remain separate laboratory decisions. The portal reads the existing immutable version and publication ledger. This phase adds no tables, migrations, staff grants, or real message delivery.

## Authorization and lifecycle

- The existing patient OTP flow issues the patient JWT. Each request revalidates session generation, account eligibility and exclusive mobile ownership. The server takes ownership from the account and facility from the configured portal. Staff and superuser tokens cannot enter these endpoints.
- `PORTAL_SYNTHETIC_LAB_REPORTS_ENABLED` defaults to false. The synthetic gate checks the isolated loopback PostgreSQL configuration, local request origin, local OTP provider and allowlist. The portal and laboratory modules must be active. The patient must have an active portal-link consent, exact synthetic account provenance, and an eligible, non-restricted record. A performing department must be active and configured for the facility.
- A visible version is sealed, is the latest issued version, has resolved applicable critical blockers and remains eligible against the current authorized result and specimen records. The exact issue and disclosure events must point to the same ready artifact.
- Detail and PDF reads lock the facility, module flags, patient, account and user before acquiring a shared order lock. They re-read current visibility, then check the private PDF's length and hash before returning structured content or bytes. An authorized access audit is part of that transaction. A concurrently committed withdrawal or invalidation prevents later ordinary reads. A corrected report needs its own issuance and disclosure.
- Successful access audit events have an operation and, for detail and PDF, an opaque version identifier. Denied access records only the operation and available trusted context. The phase preserves protected artifacts, report records and publication decisions.

## API and presentation

| Operation | Contract |
|---|---|
| GET `/api/v1/portal/capabilities/` | `lab_reports_available` describes availability of the controlled synthetic service. |
| GET `/api/v1/portal/lab-reports/` | Deterministic server pagination at 10 reports per page. Supports `q` for report number or accession, exact case-insensitive `category`, inclusive `issued_from` and `issued_through`, and `page`. The count, rows and category options are scoped to current eligible reports owned by the authenticated account. The category facet is independent of the applied filters and capped at 100 entries. |
| GET `/api/v1/portal/lab-reports/{version_id}/` | Summary and structured tests, specimen type and timestamps, observations, units, frozen reference information and flags. Uses the immutable version and does not expose staffing decisions or artifact identifiers. |
| GET `/api/v1/portal/lab-reports/{version_id}/pdf/` | Authenticated `application/pdf` attachment with a report number and version in its filename. The same private operation supplies the preview and download. |

Unknown, ineligible and corrupted versions return the same 404 for detail and PDF. The list uses current publication and artifact metadata so pagination does not require opening every file. A ready artifact with storage corruption may still appear in its owner's list until the issue is resolved, and cannot be opened. Filters never search clinical values. The endpoints set `Cache-Control: private, no-store`, `Referrer-Policy: no-referrer` and `X-Content-Type-Options: nosniff`. Patient route logging in a future deployment must minimize URLs and omit search query values.

The portal shows loading, empty, unavailable and retry states. List and detail values live in page memory. The patient client discards in-flight responses when its session changes, including PDF bytes still being read. Preview uses a temporary authenticated blob URL, while the download creates a short-lived local link. Neither report data nor PDFs are persisted in browser storage by the application. Browser preview rendering depends on the browser's PDF viewer. Focus revalidates a report detail and clears its preview. Previously downloaded files cannot be remotely revoked.

## Browser evidence

Local Chromium used the existing OTP screen, a private synthetic outbox and PostgreSQL on loopback. The browser check exercised successful sign-in, report navigation, search and category/date filters, the empty state, authenticated blob preview, PDF download and direct-route rejection after sign-out. It checked desktop and narrow layouts for horizontal overflow.

| Viewport | My Reports | Report detail |
|---|---|---|
| 1440 px | [List](evidence/c4a5c/my-reports-1440.png) | [Detail](evidence/c4a5c/report-detail-1440.png) |
| 390 px | [List](evidence/c4a5c/my-reports-390.png) | [Detail](evidence/c4a5c/report-detail-390.png) |
| 320 px | [List](evidence/c4a5c/my-reports-320.png) | [Detail](evidence/c4a5c/report-detail-320.png) |

## Verification

The synthetic test matrix covers actual patient OTP access, other patient isolation, staff and facility denial, missing disclosure, withdrawal, invalidation, supersession, corrected versions, consent withdrawal, account suspension, expired sessions, PDF tampering, search and pagination privacy, and concurrent withdrawal versus PDF authorization. The populated upgrade reused the C4A5B issued-but-uncleared checkpoint and preserved its sealed manifest and private PDF. It stayed hidden after the owner's OTP login. Fresh migration applied the existing schema with 25 LIS tables. No migration drift was detected.

| Suite | Passed |
|---|---:|
| Full Django backend | 957 |
| LIS and portal, including OTP regressions | 267 |
| LIS alone | 152 |
| LIS concurrency | 37 |
| Queue and scheduling | 307 |
| Frontend | 80 |

The overlapping backend suites ran on disposable PostgreSQL. Frontend lint and production build, Django system checks, strict OpenAPI validation, migration checks and `git diff --check` also passed. The frontend build reported its bundle-size warning.

## Pending approvals

Clinical activation and real patient report disclosure remain disabled. Hospital clinical and privacy owners still need to approve report content and scope, patient consent and eligibility rules, sensitive-test holds, critical-result and correction communication policies, historical access, recall and data retention. Consolidated developer PDF regeneration is deferred until C4A5D completes.
