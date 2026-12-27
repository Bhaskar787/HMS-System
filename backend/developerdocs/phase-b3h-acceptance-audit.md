# Phase B3H acceptance audit

## Executive decision

The implemented registration, timed scheduling, staff access and passwordless portal form a working **limited MVP**. Automated and isolated database checks support the existing workflows. This is **not a production go-live approval** or acceptance of the complete hospital design. Production OTP delivery, payment evidence, shared throttling, scheduled operations, backup/restore and independent audit protection remain outstanding. The generated API contract is incomplete.

Scope was the current branch and working tree, the Architecture & Functional Design report v1.0 (52 pages), and the developer and operations documentation. The report describes a whole hospital and a phased roadmap. Status below refers to the code actually present.

## Architecture compliance

Status terms are Implemented and verified, Implemented but not fully verified, Partially implemented, Not implemented, Deferred by approved decision, and Production configuration required. Verification refers to the tests and limited browser rehearsal below, not independent clinical certification.

| Report requirement | Implementation and evidence | Status and remaining work |
| --- | --- | --- |
| §§1–2, goals and scope, pp. 5–8 | `developerdocs/development-progress.md`, core/identity/patients/scheduling/portal and React workspace; regression suite | Partially implemented. Hospital-wide outcomes and performance targets require deployment measurement. |
| §3.1–3.4 principles, context, architecture, pp. 9–12 | Django apps, shared core models, services, selectors, permissions; `config/urls.py`, frontend router | Implemented and verified for the modular monolith and implemented domains. External hospital systems are absent. |
| §3.5–3.6 module map and stack, p. 13 | Django/DRF, PostgreSQL, JWT, React/TypeScript/Vite; core module catalog | Partially implemented. Catalog flags and role codes do not implement the corresponding clinical modules. |
| §4.1 registration and MPI, pp. 15–16 | `patients/{models,services,selectors,serializers,views}.py`, `patients/tests*.py` | Partially implemented. UUID, UHID, contacts, identifiers, consent and exact duplicate checks exist. Fuzzy/phonetic matching, approved merge/unmerge UI, photo, printing, scheme verification and BS entry need further work. Family portal access is deferred for safety. |
| §4.2 scheduling and queue, pp. 16–18 | `scheduling/{models,services,selectors,booking_intents,views}.py`, `tests_b3d.py`, `tests_b3g.py` | Partially implemented. Timed slots, booking, cancellation, rescheduling, check-in, consultation states, expiry and no-show exist. Token queues, priority displays, waitlists, leave notifications, resource booking and telehealth are absent. Real payment is deferred. |
| §4.3 OPD and EMR, pp. 18–19 | Scheduling consultation state and identity role catalog | Not implemented as a clinical record module. Signed notes, orders, diagnoses and prescriptions remain future work. |
| §4.4 emergency, p. 19 | Module catalog only | Not implemented. Triage, emergency encounters and safety workflows remain future work. |
| §4.5 inpatient and nursing, pp. 19–20 | Module catalog only | Not implemented. Admissions, beds, transfers and medication administration remain future work. |
| §4.6 theatre and ICU, p. 20 | Module catalog only | Not implemented. Theatre lists and intensive-care charts remain future work. |
| §4.7 laboratory, pp. 20–21 | Module catalog only | Not implemented. Orders, specimens, results, authorization and critical-result escalation remain future work. |
| §4.8 radiology and imaging, pp. 21–22 | Module catalog only | Not implemented. RIS/PACS, reporting and imaging integration remain future work. |
| §4.9 pharmacy, pp. 22–23 | Module catalog only | Not implemented. Dispensing, stock and medication safety remain future work. |
| §4.10 inventory and procurement, p. 23 | Module catalog only | Not implemented. Stock, purchasing and expiry controls remain future work. |
| §4.11 billing, revenue and insurance, pp. 24–25 | Scheduling holds and demo confirmation only | Not implemented as billing. Invoices, claims, receipts, refunds and real payment evidence remain future work. |
| §4.12 finance, p. 25 | Module catalog only | Not implemented. General ledger and reconciliation remain future work. |
| §4.13 HR and rosters, p. 26 | `identity/models.py` staff profiles, practitioner schedules | Partially implemented for access and scheduling. Payroll, leave and workforce rostering remain future work. |
| §4.14 support services, p. 26 | Module catalog only | Not implemented. CSSD, dietary, transport and other support workflows remain future work. |
| §4.15 portal and mobile, pp. 26–27 | `portal/{otp,patient_otp,access,views,otp_views}.py`, `tests_b3c.py`, `tests_b3e.py`, `frontend/src/features/portal` | Partially implemented. Single-facility mobile OTP, assisted linking, own appointments and cancellation exist. Real SMS requires configuration. Family accounts, mobile app, reports, prescriptions, bills, reminders and sensitive-result release remain future work. |
| §4.16 reporting and MIS, p. 27 | Staff overview and scoped appointment/patient counts in frontend | Partially implemented. Operational overview exists; clinical, financial and statutory reporting are absent. |
| §4.17 administration, p. 27 | Core and Identity admin controls, `identity/rbac*.py`, `role_admin_views.py`, `clinical_setup_views.py`; RBAC and admin tests | Implemented and verified for facilities, modules, staff, delegated roles and doctor setup. Production operator procedures remain required. |
| §5.1–5.4 domain model, identifiers and masters, pp. 28–30 | Core, patient UUID migration, scheduling FKs, `NumberSeries`, geography and seed command | Partially implemented. Patient and scheduling integrity tested. Encounter-centred clinical model and broader masters remain future work. |
| §5.5–5.6 retention, backups and analytics, p. 30 | `operations-b3g.md`, cleanup command and append-only consent/audit controls | Production configuration required. Retention policy, encrypted off-site backups, restore drills and analytics pipelines are not deployed. |
| §6.1–6.3 integration patterns, events, external interfaces, pp. 31–33 | Modular services and security audit events; `portal/sms.py` provider interface | Partially implemented. No real SMS/payment, external interoperability, durable event bus or vendor interfaces. |
| §6.4–6.5 API and devices, p. 34 | Versioned URLs, DRF, drf-spectacular, pagination, booking keys | Partially implemented. OpenAPI omits views, pagination is page-based, booking keys remain optional, and FHIR, webhooks, ETags and device integration are absent. |
| §7.1–7.3 security, IAM and role matrix, pp. 36–37 | `identity/{access,permissions,rbac_catalog,authentication,sessions}.py`, admin and B3A/B3B tests | Implemented and verified for staff boundaries, role delegation, session revocation and doctor self-setup. Other matrix columns are permissions only. |
| §7.4–7.5 privacy and audit, p. 37 | `core/crypto.py`, `core/audit.py`, `core/models.py`, patient privacy and admin tests | Partially implemented. Sensitive identifiers, restricted/merged patient controls and scoped audit events exist. Independent hash chaining, external immutable storage and exhaustive clinical access logging remain outstanding. |
| §7.6–7.8 secure operations, clinical safety, compliance, pp. 38–39 | Tests, throttles, security checks and documented limitations | Production configuration required. Shared throttles, transport deployment, independent penetration testing, incident response and clinical safety sign-off remain required. No legal or clinical compliance certification established. |
| §8 non-functional targets, p. 40 | Pagination, scoped queries, PostgreSQL locking and automated tests | Implemented but not fully verified. No representative load, resilience, accessibility, uptime or recovery benchmark was executed. |
| §9.1–9.7 deployment and operations, pp. 41–44 | `infrastructure/docker-compose.yml`, `.env.example`, `operations-b3g.md`, `hms_job.py` | Production configuration required. Compose supplies local PostgreSQL only. TLS, Redis, scheduler, monitoring, release pipeline and disaster recovery need deployment and drills. |
| §10.1–10.6 rollout, governance, migration and quality, pp. 45–48 | Django migrations, test suites, developer setup and security guides | Partially implemented. Disposable rehearsals passed; hospital data profiling, sign-off, training, downtime plan and release governance are outstanding. |
| §11 future enhancements, p. 49 | No implementation claimed | Not implemented. Ambient notes, coding assistance, prediction and forecasting require separate governance and scope. |
| Appendices A–B glossary and sample API, pp. 50–52 | Developer guides and generated OpenAPI | Partially implemented. Contract generation needs the missing serializers and strict validation before publication. |

## Module and integration review

- Core manages facility/department records, module switches, number series, geography and audit infrastructure. Active scope is checked by services and authorization helpers. Admin mutation restrictions and append-only application controls are covered by core and identity admin tests.
- Identity separates staff and patient JWT audiences, checks session generations and active assignments, supports credential setup/reset and restricts delegation by effective permissions. Role assignment and object access are scoped. The role catalog also contains future modules. Existing staff can view My Access.
- Patients uses UUID primary keys and group-scoped UHID numbering. Registration is transactional, normalizes contacts, detects exact duplicates and preserves consent history. Restricted and merged records are filtered by existing policies. The exact-match duplicate check does not fulfill the report's fuzzy matching requirement.
- Scheduling uses PostgreSQL locking and unique constraints for active bookings, snapshots session end and applies the default 30-minute Kathmandu grace period to booked appointments. Holds expire after ten minutes. Staff cannot manually confirm payment-required online holds. Optional idempotency keys persist for the retention period.
- Portal resolves one configured active facility, uses OTP challenges and assisted verification for existing records, enforces patient ownership and module switches. Legacy password credentials are retired by migration. Production booking remains unavailable without approved payment evidence.
- Frontend uses separate staff and patient session clients, effective permissions, route guards, scoped navigation, shared refresh and logout handling, and paginated appointment views. The browser rehearsal below covers a subset of those flows.

## Confirmed issues and B3H corrections

| Finding | Result |
| --- | --- |
| CORS hardcoded to localhost; HTTPS/HSTS and secure cookies lacked production defaults | Configurable origins, production transport defaults and deployment checks added. Trusted proxy headers remain opt-in. Production checks reject debug, wildcard/empty hosts, insecure transport/cookies and HTTP origins. TLS termination and certificate management remain operational requirements. |
| Portal appointment list schema described an array despite pagination; booking key undocumented | Corrected the page envelope and documented the optional header for both booking APIs. No booking behavior changed. |
| Portal OTP endpoints and capabilities missing from generated schema | Added request/response annotations. Added return types for serializer method fields. Remaining schema omissions are listed below. |
| Legacy callers can omit booking idempotency keys | Confirmed compatibility behavior. Requiring the header needs a coordinated client migration and approval. |
| No independent audit hash chain | Confirmed application-level immutability only. External immutable storage and verification require operational design. |

## Verification

All database work used a separately initialized PostgreSQL 16 instance on port 55446, with B3H-only databases and synthetic fixtures. No development database was migrated or reset. No real SMS or payment was sent. Browser testing used separate local servers on ports 5174 and 18451 and a test-only in-process SMS capture.

| Check | Result |
| --- | --- |
| Backend baseline | `python manage.py test --noinput` before corrections — 474 passed |
| Backend final | `python manage.py test --noinput` — 477 passed in 177.039 seconds, including 3 new deployment checks |
| Frontend | `pnpm exec tsc -b`, `pnpm build`, `pnpm lint`, `pnpm test` — passed, 49 tests, 0 failed or skipped |
| Django | `python manage.py check` passed; `makemigrations --check --dry-run` reported no changes |
| Compilation and packages | `python -m compileall -q apps config` passed; `python -m pip check` found no broken requirements |
| Deployment | `HMS_ENVIRONMENT=production python manage.py check --deploy` reported 33 warnings, including schema diagnostics, missing OTP and Redis and deliberately disabled HSTS subdomain/preload options. These are not evidence of a deployed TLS endpoint. |
| OpenAPI | `python manage.py spectacular --file /private/tmp/b3h-final-schema.yml --validate` exited 0 with 111 error occurrences across 23 unique omitted views and 6 warnings. Strict `--fail-on-warn` exited 1. Contract acceptance remains open. |
| Dependency advisories | `pnpm audit --json` returned 0 vulnerabilities for the resolved frontend tree at audit time. `pip-audit` was unavailable, so backend advisory status is unverified. |
| Clean install | A temporary frontend frozen-lockfile offline install attempt encountered registry DNS retries and was interrupted. Existing dependencies were used for build and tests. Fresh backend installation was not independently tested. |
| Git | `git diff --check` passed. No commits, pushes, stashes or resets were performed. |

### Browser rehearsal

Authenticated synthetic staff login succeeded for front office, doctor and hospital administrator. The receptionist could open registration; the attempted UI submission returned HTTP 400, so successful browser registration is unverified. A separate synthetic API reproduction with valid data returned 201. Doctor clinic sessions rendered and survived refresh. Direct navigation to role assignments as doctor redirected to access unavailable. Administrator role management rendered and logout succeeded. Patient OTP sign-in with a preverified synthetic account succeeded, appointment history rendered, refresh restored the session and sign-out succeeded.

New-patient registration and OTP completion, assisted recovery, browser booking/cancellation, facility switching, module disablement, mobile layout, and full loading/error-state coverage remain unverified in the browser. Browser booking was unavailable with payment disabled. Automated regression tests cover these areas where applicable; this does not substitute for browser verification.

### Database rehearsal

Fresh `python manage.py migrate --noinput` and `seed_initial` passed. An independent synthetic upgrade used Django's MigrationExecutor from patients 0003 and scheduling 0006 through patients UUID conversion, scheduling 0009 and portal 0002, then all leaf migrations. Assertions verified the appointment points to the converted patient UUID, the UHID is unchanged, the legacy password is unusable, the session version increments, verification is cleared and the session deadline is populated.

Patient UUID migration is PostgreSQL-specific and atomic. Scheduling 0006 refuses populated unmapped legacy scheduling rows. Portal 0003 irreversibly retires legacy patient-only passwords and clears verification; it deliberately protects staff and superusers. Scheduling 0009 reconstructs session end from matching schedules and slot timing, which may differ from historical reality if schedules changed. Check the actual data before rollout. BookingRequest 0010 adds persistent idempotency records.

### Safe deployment sequence

1. Inventory migration state, unmapped scheduling rows, duplicate identifiers and constraint violations. Rehearse against a protected, authorized clone with representative volume and obtain clinical and operational sign-off.
2. Freeze writes, take an encrypted full backup and verify restoration to an isolated database. Preserve migration crosswalks and record counts. Establish a rollback decision point before irreversible migrations.
3. Apply migrations in dependency order in an approved release window. Do not fake migrations or infer missing practitioner mappings. Verify foreign keys, counts, UHIDs, session deadlines and account recovery state.
4. Configure TLS, exact hosts and origins, trusted proxy behavior, secrets, Redis, OTP delivery and scheduler. Verify health and authorization with synthetic accounts before reopening writes.
5. If an irreversible migration fails acceptance, stop writes and restore the verified backup under the recovery plan. Do not reverse credential retirement to restore passwords. Reconcile any writes made after the backup.

## Production readiness and remaining risks

| Classification | Required action |
| --- | --- |
| Production release blocker | Configure and independently verify a real SMS provider and HMAC key. Without delivery, OTP fails safely. Arrange assisted identity verification and support for shared or email-only legacy accounts. |
| Production release blocker | Payment gateway and approved payment evidence are absent. Payment-required online booking is unavailable in production. Manual counter-payment verification and gateway integration require approved workflows. |
| Required configuration | Configure HTTPS termination, exact allowed hosts and HTTPS origins, secure secrets, encryption keys, database credentials and shared Redis. Trust forwarded-proto only when the proxy strips client-supplied headers. Review HSTS subdomains/preload before enabling. |
| Required configuration | Deploy and monitor `hms_job generate_slots`, `expire_holds`, `mark_no_shows` and `cleanup` per `operations-b3g.md`. Session advisory locks require direct PostgreSQL session affinity. No scheduler was deployed. |
| Production release blocker | Establish encrypted backups, tested restore and recovery objectives, access monitoring, incident response and external tamper-evident audit storage. Application immutability cannot prevent database administrator tampering. |
| Security improvement | Browser sessionStorage is accessible to same-origin JavaScript. Apply CSP and review XSS exposure; moving to HTTP-only cookies requires a separately approved authentication design. Django Admin uses session authentication separately from API JWT checks. |
| Security improvement | Require booking idempotency keys after client migration. Review audit event coverage and retention. Do not log patient details, credentials, OTPs or recovery tickets. |
| Operational improvement | Fix remaining OpenAPI omissions and verify a fresh install, dependency advisories, container scans, performance, mobile browser journeys and multi-facility switching. |
| Future feature | Complete the clinical, diagnostic, pharmacy, finance, mobile and other modules in the architecture matrix through separately approved phases. |

The targeted tracked/untracked text scan found placeholder environment entries in `backend/.env.example`, test settings in `portal/tests_b3e.py` and environment lookups in `config/settings.py`. No private-key or common token-prefix matches were found in the scanned text files. This is a heuristic scan, not proof of absence. Ignored local environment files and database dumps must be excluded from archives; protect backups separately. The Compose password is a local-only example.

## Setup and audit scope

Use `backend/.env.example`, pinned backend requirements, PostgreSQL, `seed_initial`, and `frontend/pnpm-lock.yaml`. See `setup.md`, `security.md`, `patient-portal-otp.md` and `operations-b3g.md`. Use a dedicated database for tests and never copy development credentials into deployment. The local Compose file supplies only the database. Deploy jobs and external services separately. Portal access requires an active configured facility and enabled modules.

Remaining schema omissions include identity onboarding and role administration, clinical setup, scheduling department/practitioner discovery, patient detail/registration options and health check. The schema command's zero exit without strict mode does not establish complete API coverage.

## B3H file and Git record

Changes made in B3H

- `backend/config/settings.py`, `backend/.env.example` — production transport and origin settings.
- `backend/apps/core/checks.py`, `backend/apps/core/tests_deployment.py` — deployment validation and tests.
- `backend/apps/portal/otp_views.py`, `backend/apps/portal/views.py`, `backend/apps/portal/serializers.py` — OpenAPI annotations and response typing.
- `backend/apps/patients/serializers.py` — response typing.
- `backend/apps/scheduling/views.py`, `backend/apps/scheduling/serializers.py` — booking header documentation and response typing.
- `backend/developerdocs/phase-b3h-acceptance-audit.md` — this report.

The branch remained `bhaskar`. The final working tree contained 84 modified tracked files, 52 untracked entries and one previously deleted file, with no staged changes. Most changes predate B3H. No commit or push was made. No migration files were added. The B3H-only PostgreSQL instance and test servers were removed after verification.
