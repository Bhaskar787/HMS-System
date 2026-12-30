# C1I3B — Visit integrity

## Conflict policy

The existing appointment and walk-in constraints define one active place per
patient UUID, practitioner and Asia/Kathmandu calendar day. Practitioner
eligibility binds the practitioner to the facility and applicable department.
Different doctors can see the same patient on the same day. This rule applies
across sessions for the same doctor. A live hold counts as active until its
expiry. Cancelled, expired, completed, no-show and rescheduled records remain
historical and do not occupy an active place.

## Transaction strategy

Booking, rescheduling, confirmation and walk-in issuance use the existing
practitioner row lock before checking visit conflicts. The shared
`visit_conflict` selector checks appointments and walk-in tickets. Booking
and confirmation also lock the patient and revalidate eligibility. Rescheduling
keeps the old record and creates its replacement in the same transaction, so a
failed replacement rolls back the state change.

Keyed staff booking locks the practitioner before the actor, matching issuance.
Patient booking locks the portal account and user before the practitioner,
matching portal cancellation. The existing actor-scoped booking key and payload fingerprint
continue to govern retries. Ticket numbering retains its practitioner advisory
lock and the unique session/day/token constraint. The existing per-table
active-visit and slot constraints remain in place. They cannot enforce a
cross-table conflict without the shared transaction protocol.

## Future encounters

A future encounter service should reference the immutable patient UUID and
retain the UHID for display. It should associate an encounter with the
originating appointment or walk-in ticket using a unique source relationship,
and serialize creation on that source. A rescheduled appointment is a
historical predecessor, not a second encounter. Do not use patient/day alone
as an encounter uniqueness key, since different practitioners may legitimately
consult on the same day. Cross-source reconciliation requires an explicit
clinical workflow.

## Boundaries

No clinical encounter, new permission, schema change or public QR behavior is
introduced. Direct SQL and future writers that bypass the services do not
participate in the shared cross-table lock protocol.

## Verification

- Full backend regression: 768/768 passed on disposable PostgreSQL.
- Queue, scheduling, portal and patient suites: 559/559 passed before the final
  portal-account locking adjustment. The final full run included these suites.
- Focused C1I3B, C1I3A and booking-intent tests: 28/28 passed before the final
  portal-account locking adjustment.
- Frontend: 77/77 tests passed. Lint, TypeScript and build passed.
- Django checks, migration drift, Python compilation and Git diff checks passed.
- No schema changes or migrations were required.
