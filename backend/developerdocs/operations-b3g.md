# Scheduling operations

Run `python manage.py hms_job generate_slots` nightly, `hms_job expire_holds` every minute, `hms_job mark_no_shows` every five minutes and `hms_job cleanup` hourly from an external scheduler. Use the same PostgreSQL database as the application. The wrapper takes a PostgreSQL session advisory lock per job and exits on overlap. Configure scheduler timeouts and alert on nonzero exits or missed runs. Retry failed jobs on the next scheduled run. No scheduler is deployed by this change.

Cleanup removes expired OTP challenges older than OTP_CHALLENGE_RETENTION_DAYS (default 30) and expired booking keys. Abuse buckets, assisted verification records, patient records, appointments and audit events are retained. BOOKING_KEY_RETENTION_HOURS defaults to 48. After cleanup a reused key can create a new booking if normal booking constraints permit it.

Booking POSTs accept an optional UUID Idempotency-Key header for compatibility. Identical authorized requests replay the referenced appointment. Different payloads conflict. Clients should retain the key for ambiguous failures and create a new key for a new intent. Appointment list responses contain count, next, previous and results. Use page and page_size (default 20, maximum 100).

Appointment lifecycle events use the existing SecurityAuditEvent store. This store has application-level immutability only. External write-once storage and hash chaining remain outstanding. Production rollout requires migration 0010, scheduler configuration and monitoring. No production deployment is performed here.

## Deployment and recovery

Run migrations in an approved release window after a backup and staging verification.
Use a dedicated scheduler with a direct PostgreSQL session connection. Session advisory
locks require connection affinity and must not be used through transaction pooling.
Run commands as the application service account with the same environment and database
configuration as Django. Use the configured Asia/Kathmandu timezone for nightly runs.

Schedule examples (install only after operational approval)

| Frequency | Command after `python manage.py` |
| --- | --- |
| Nightly | `hms_job generate_slots` |
| Every minute | `hms_job expire_holds` |
| Every five minutes | `hms_job mark_no_shows` |
| Hourly | `hms_job cleanup` |

Check exit codes and duration, alert on failures and missing successful runs, and
monitor backlog age. Commands can be rerun after interruption. Allow in-progress
jobs to finish during shutdown. A skipped overlapping job is reported as skipped.
Do not send raw exception details to external logs.

## Access reviews

Appointment list events record page, result count and authorized department when
selected. Detail events record the internal appointment identifier. Portal history
is scoped to the authenticated account. Patient directory and patient detail retain
their existing scoped audit events. The application audit store is not independently
tamper-evident. A future deployment should export signed, chained batches to a
separately controlled immutable store and alert on verification failure.

## Compatibility and limits

Older clients may omit the key and receive ordinary non-idempotent booking behavior.
Require the header at the API boundary in a coordinated client migration before
claiming all booking requests are retry-safe. Keys expire after the configured
retention window. A successful replay returns current authorized appointment data,
which may have changed since creation. Keep TLS, encrypted backups, restricted
database credentials and independent monitoring in the production deployment.
