# Known limitations and roadmap

This list distinguishes observed gaps from possible future improvements. It is not a commitment to implement every item.

| Area | Current evidence | Remaining work / limitation |
|---|---|---|
| Module breadth | Module and role catalogs include many HMS domains | Most catalogued areas (EMR, lab, pharmacy, billing, IPD, etc.) do not have verified complete backend/frontend workflows; implement only with API and policy design |
| Scheduling operations | Slot generation, hold expiry, no-show commands exist | Compose does not run a scheduler/worker; deployment must configure safe recurring jobs and monitoring |
| Dashboard metrics | Frontend dashboard uses navigation/workspace context | No verified dashboard aggregate API; do not show synthetic counts/charts |
| Pagination | Patient search paginates; audit APIs were observed returning bounded lists (up to 200) | Audit-history pagination may be needed at scale; requires coordinated API/client design, not a UI-only change |
| Database verification | PostgreSQL is project DB and some lock-sensitive tests require it | Run current full suite on isolated PostgreSQL; existing test DB name prompt can risk user data if answered blindly |
| Timestamp refactor | `AuditedModel` currently inherits `TimeStampedModel` in modified worktree | Confirm migration drift and full test result in the intended DB before merging/deploying |
| Frontend localization | Locale selector/structure exists in UI | Complete English/Nepali translation coverage and Bikram Sambat presentation are not established by current source review |
| Error monitoring | API returns structured validation/business errors and audit records | No separately verified production observability/alerting stack in repo infrastructure |
| Architecture report | Existing architecture document contains intended features and stale scheduling-route statement | Keep report aligned with source; future module descriptions must remain explicitly planned |

## Recommended sequence

1. Re-run backend and frontend checks on the current working tree and a disposable PostgreSQL database.
2. Resolve timestamp migration status and review migration SQL before deployment.
3. Configure operational scheduling commands with idempotency, monitoring and documented cadence.
4. Add browser-level integration coverage for authentication, patient search and appointment booking.
5. Design missing module APIs and permissions before adding UI, and avoid granting access based only on role labels.
6. Evaluate audit list pagination when expected event volume and retention policy are known.
