# Known limitations and production requirements

## Current scope

The implemented workflows cover core configuration, identity and RBAC,
patient registration, scheduling, queue and the passwordless patient portal.
Catalog entries for other modules do not establish complete workflows.
Queue ticketing and public waiting-hall boards are integrated through C1I4A.
C4A2 implements the laboratory catalogue. C4A3A and C4A3B add isolated synthetic orders and specimen collection. Laboratory clinical workflows, full clinical records, pharmacy, billing and external interoperability remain future work.

## Deployment requirements

- Configure and independently verify a trusted SMS provider. Local synthetic
  OTP provenance never establishes real mobile ownership.
- Integrate approved payment evidence and counter-payment verification.
  Demo confirmation creates no financial transaction and is not for production.
- Configure HTTPS, trusted origins, a shared throttle cache and protected secrets.
- Deploy a monitored scheduler for slot generation, expiration, no-shows and
  cleanup. Compose supplies PostgreSQL only.
- Establish encrypted backups, tested restoration, incident response,
  independent audit protection and clinical safety review.
- Conduct load, accessibility, penetration and deployment testing.
  Application audit immutability does not prevent database administrator edits.

## Other gaps

Patient duplicate checks do not provide advanced fuzzy matching. A merge
model does not establish a complete merge and unmerge workflow. Browser
sessionStorage remains accessible to same-origin JavaScript. Client booking
keys are optional for compatibility and in-memory fallback cannot survive
a reload. Localization coverage and full browser journeys need further
verification. Staff invitation delivery and complete browser recovery have
not been manually verified in this documentation phase.

## C4A4A laboratory result workflow limits

Bench entry remains confined to synthetic development and testing. Clinical reference interpretation, verification, authorization, amended reports, clinical PDF delivery, analyzers and patient portal access require later phases. Prior edit generations are preserved in the database, and the bench results API returns the current snapshot of each numbered result.

[C4A4A result entry](phase-c4a4a-laboratory-result-entry.md)

## C4A4B laboratory review limits

Independent laboratory review remains confined to synthetic development and testing. Unresolved reference rules or unavailable observations block authorization. Clinical production activation, critical communication, report release, amendments, withdrawals, patient access and analyzer integrations require later approval.

[C4A4B laboratory result authorization](phase-c4a4b-laboratory-result-authorization.md)

## C4A4C clinical approval boundaries

Critical assessment and communication are synthetic. Preliminary communication, external transport, recipient relationships beyond the originating order, real escalation deadlines and any acknowledgment requirement for report release remain pending clinical approval.

[C4A4C critical result communication](phase-c4a4c-critical-result-communication.md)

## C4A5A report limits

Synthetic reports require complete authorized test coverage. The private local adapter uses bounded verified reads and a provisioned private directory. Production storage, multilingual font coverage, interpretation and release policies require separate validation.

[C4A5A report foundation](phase-c4a5a-laboratory-report-foundation.md)

## C4A5B synthetic release limits

Synthetic issuance and clearance produce no patient-facing publication, external notification, or clinical issuance. Metadata-only amendments, clinical critical correction notices and controlled historic artifact retrieval require later approval.

[C4A5B report lifecycle](phase-c4a5b-report-lifecycle.md)
