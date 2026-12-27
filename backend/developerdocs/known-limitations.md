# Known limitations and production requirements

## Current scope

The implemented workflows cover core configuration, identity and RBAC,
patient registration, scheduling, queue and the passwordless patient portal.
Catalog entries for other modules do not establish complete workflows.
Queue ticketing and public waiting-hall boards are integrated through C1I4A.
Full clinical records, laboratory, pharmacy, billing and external interoperability
remain future work. C2A and later remain pending.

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
