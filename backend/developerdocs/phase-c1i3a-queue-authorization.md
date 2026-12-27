# C1I3A queue authorization

Walk-in issuance requires an active staff profile and an explicit `queue.write`
grant in the selected facility. Department-scoped grants apply only to the
authorized department. General patient visibility also requires the existing
active patient department grant for department-only access. Facility-wide
queue grants retain their facility scope. Restricted and merged patients remain
excluded. Issuance does not create a clinical access grant.

Issuance rechecks scope and session eligibility in the transaction and shares
the practitioner lock used by scheduled booking. Ticket allocation retains its
separate PostgreSQL advisory lock. Board management uses the existing
`admin.write` permission and checks the board's department on every mutation.
Read-only Admin views apply explicit scope and patient privacy filters.
Public board links remain separate from staff management.

The authenticated profile returns `queue_permissions` for the selected scope.
Navigation uses those explicit permissions; system superuser status alone
does not grant queue authority. Refresh the session after role changes.

This phase does not resolve every C1I2 finding. In particular, review schedule
lifecycle dependencies on active walk-in tickets, public ticket semantics, and
transactional audit coverage in subsequent approved work.
