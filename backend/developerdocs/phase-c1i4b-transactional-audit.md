# Phase C1I4B — Transactional queue audit

## Findings

C1I2 identified ticket success events written in views after service commits,
missing board mutation events and a bulk no-show update without per-ticket
events. Inspection confirmed these paths. Queue audit records also included
token labels, which are no longer needed in new metadata.

## Transaction boundaries and coverage

The existing SecurityAuditEvent and record_security_event infrastructure is
used throughout. Ticket services write mandatory success events before their
atomic blocks exit. Board writes and their events share the existing view
transaction. No-show processing locks eligible rows in primary-key order
and writes each transition and event in one transaction. An audit failure
rolls back the mutation. An outer rollback also removes the success event.
No-show eligibility remains issued, waiting or called before the current
Kathmandu date. Repeated runs do not transition already processed rows.

| Operation | Action | Actor |
| --- | --- | --- |
| Issue | walk_in.issued | Staff |
| Check in | walk_in.checked_in | Staff |
| Cancel | walk_in.cancelled | Staff |
| Call | walk_in.called | Staff |
| Start | walk_in.consultation_started | Staff |
| Complete | walk_in.completed | Staff |
| Send back | walk_in.sent_back | Staff |
| Automated no-show | walk_in.no_show | System |
| Create board | queue.board.created | Staff |
| Rename board | queue.board.updated | Staff |
| Enable / disable | queue.board.activated / queue.board.deactivated | Staff |
| Rotate link | queue.board.link_rotated | Staff |

A combined board status and name change records the status action once.
Success metadata contains department ID, source and applicable old/new
status. Resource references and facility are stored in the existing event
columns. No QR code, board link, contact, narrative, password, token label
or request headers are included. Queue events omit network addresses.
Authorization denials and rejected queue operations use separate failure
events after service rollback, with only the HTTP method as metadata.
Unauthorized facility selections never reveal another facility's records.

## Concurrency and visibility

Existing practitioner, token allocation, patient and ticket locks remain in
place. Ticket transition state is checked under the ticket lock. The existing
hms_job advisory lock remains unchanged. PostgreSQL tests cover concurrent
cancellation, booking conflicts and repeat no-show execution. No-show processing
currently uses one transaction for all eligible rows, so large backlogs may
require a separately reviewed batching strategy.

The existing RBAC Security events workspace remains facility-wide and requires
admin.read. Its server-side filters and signed cursor pagination are unchanged.
Only allowlisted status, department and source fields are returned for queue
events. Department-only administrators cannot read facility-wide history.
Details remain read-only. Existing historical event metadata is not rewritten.

## Verification

Full backend 802 passed, queue and scheduling 304 passed, new focused tests 8
passed, frontend 79 passed. Django checks, migration drift, strict OpenAPI,
Python compilation, TypeScript, build, lint and git diff checks passed.
Synthetic browser testing verified issue, cancel, call, send back, start,
complete, board creation and rotation, event filtering, pagination and details.
Unauthorized workspace access and redaction were verified by automated tests.
All database writes were confined to disposable PostgreSQL.

## Limitations

External tamper-evident storage remains deferred. Database administrators can
still alter records directly. Failure events cannot be guaranteed when the
audit database itself is unavailable. No schema or RBAC changes are required.
