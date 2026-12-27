# Phase C1I4A — Public QR ticket and waiting-hall boards

## Findings and changes

The /t/:code route loaded the board component, which called the board API with
a ticket code. The ticket route now renders a dedicated ticket status page
using GET /api/v1/queue/ticket/{code}/. The board remains at /board/:code and
uses GET /api/v1/queue/board/{code}/. Neither public request includes staff
credentials. QR codes contain the public frontend origin and opaque ticket
code only. Set VITE_PUBLIC_FRONTEND_URL to the externally reachable HTTP(S)
origin when the staff browser origin differs. Without it, the current origin
is used. Configure the API origin and CORS separately.

Public ticket responses are scoped to the ticket's facility, department,
practitioner and date. Estimates are returned only for current-day waiting
tickets. The UI distinguishes issued, waiting, called, in consultation,
completed, cancelled and no-show. It does not display patient identity.
The existing call ordering, priority, send-back and lifecycle rules remain
unchanged. A discovery query now removes model ordering before distinct
selection to avoid duplicate doctor options across weekdays.

Board queries enforce the configured facility and department. An inconsistent
board association is rejected. Link rotation and deactivation retain their
existing behavior. Public responses use no-store caching. The frontend omits
referrers, polls sequentially, pauses hidden pages and backs off on errors
and rate limits. The existing per-IP limits remain 120/minute for boards and
60/minute for tickets. Configure production reverse proxies and access logs
to redact public codes in URL paths. Anyone holding a live link can view its
limited public information. No new expiry or visibility policy was introduced.

## Synthetic browser acceptance

An isolated PostgreSQL instance and synthetic staff and patients were used.
The rendered slip QR image was decoded locally and its origin and /t/ path
verified before opening it in a separate unauthenticated tab. Browser checks
covered waiting, called, send-back, in consultation and completed states.
A synthetic issued ticket was checked in on its session date. Separate
synthetic fixtures verified cancelled, no-show and future issued pages without
live wait estimates. Board creation, public opening, link rotation, rejection
of the old link, deactivation and rejection of the disabled link were verified.
Mobile 390px and television 1920px layouts were inspected.

The print button invoked the browser print request, but the embedded browser
did not expose a verifiable print preview or physical print result. Printing
on a target workstation remains a manual acceptance check.

Screenshots are in evidence/c1i4a. Synthetic fixtures and the test server were
isolated from hms_db. No SMS or email was sent.

## Verification

| Check | Result |
| --- | --- |
| Full backend | 794 passed |
| Queue and scheduling | 296 passed |
| New C1I4A tests | 5 passed |
| Frontend | 79 passed |
| Frontend build and lint | Passed |
| Django system checks | Passed |
| Migration drift | None |
| Strict OpenAPI validation | Passed |
| Python compilation | Passed |
| Git diff check | Passed |
