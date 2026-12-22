# Phase B3I verification

## Findings and changes

Appointment transitions had overlapping success audit paths. Successful events now originate in the scheduling services, with the actor, facility, department and state changes where applicable. Rescheduling associates the original and replacement. Failed authorization auditing remains separate. Historical events are retained.

Check-in previously lacked the approved arrival window. Booked appointments can now be checked in on their Kathmandu calendar date through the captured session end plus the configured grace period, inclusive. The default remains 30 minutes. Eligibility is rechecked under a lock. The frontend uses the backend eligibility flag.

Assisted recovery was missing from the normal patient profile, and the staff request was interpreted as a patient JWT because of its URL. The profile action and narrowly scoped staff audience handling were corrected. Other portal routes retain patient audience validation.

Staff and patient booking retries now retain a scoped key in tab session storage until success. The server continues to accept keyless requests for compatibility. Reuse with a different payload or after expiry returns a conflict. Storage failures fall back to in-memory keys.

## Verification

The full backend suite passed 487 tests on disposable PostgreSQL, compared with 477 at the B3H baseline. The frontend passed 51 tests, compared with 49. TypeScript/Vite build, lint, Django checks, migration drift, Python compilation and Git whitespace checks passed. No migrations were added.

Strict OpenAPI validation passed without warnings. A comparison against registered application API routes found all 70 methods in the schema, excluding documentation and schema-serving routes. Endpoint annotations describe the existing contracts.

Local browser checks used synthetic accounts and an isolated PostgreSQL database. Staff and superuser access, doctor setup, receptionist registration, patient OTP registration and login, booking, rescheduling, cancellation and consultation transitions were exercised. Facility switching and module toggling were checked. Unauthorized navigation and revoked and expired sessions returned to the appropriate guarded state. Desktop and mobile layouts were inspected. The mobile portal navigation can clip at narrow widths and warrants further review.

Assisted recovery issuance was exercised in the browser. API tests verified ticket expiry, single use, OTP verification and authorization, including the module switch. Consent was recorded against the synthetic patient with its type and timestamp. The earlier registration HTTP 400 was not reproduced with normal date entry. Automated date filling had failed to update React state during the investigation.

A fresh Python environment installed the declared requirements. A frozen pnpm installation succeeded in a temporary directory. A fresh PostgreSQL 17 Compose instance passed migrations, seeding, RBAC synchronization and slot generation. The seed contains no clinic sessions, so slot generation produced zero slots. Practitioner setup and generated availability were verified separately in the isolated browser environment. The backend dependency advisory audit reported no known vulnerabilities at the time of the check.

## Remaining work

The browser used a private test SMS capture provider with normal OTP validation and expiry. No real SMS or payment gateway was integrated. Demo confirmation remains restricted to explicitly configured development or test environments.

Production still requires approved SMS and payment integrations, counter-payment evidence, shared throttling, monitored scheduling jobs, backups and restore drills, independent audit protection and deployment security review. The queue and other deferred clinical modules remain outside this phase. The booking key fallback cannot survive a reload when browser storage is unavailable.

Phase C1 may be planned for the verified limited MVP after reviewing these limitations. This verification does not authorize production deployment or begin Phase C1.

## Phase files

- Backend scheduling `scope.py`, `services.py`, `serializers.py`, `views.py`, `tests.py`, `tests_b3d.py` and `tests_b3i.py`.
- Backend portal `views.py`, `otp_views.py` and `tests_b3i.py`; identity `authentication.py`, `clinical_setup_views.py`, `onboarding_views.py`, `rbac_views.py`, `role_admin_views.py` and `views.py`.
- Backend core `views.py` and `schema_serializers.py`; patients `serializers.py` and `views.py`; configuration `settings.py` and `schema_enums.py`.
- Frontend patient profile, portal pages, appointment management, appointment presentation and scheduling API types. Shared `bookingIntent.ts` and its `booking-intent.test.mjs` tests.
- Documentation `scheduling-security.md`, `setup.md` and this report.

The working tree contained earlier modifications and untracked files before this phase. These paths may also contain earlier work.
