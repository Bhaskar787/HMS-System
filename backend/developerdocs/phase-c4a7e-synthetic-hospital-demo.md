# C4A7E — Synthetic hospital demonstration

## Scope and environment

Browser acceptance used the Carepoint UI and its real API against the retained
local PostgreSQL database `hms_otp_dev_c4a7e`, on loopback port 55450. Django
ran on 18004 and Vite on 15173. Synthetic fixtures provisioned staff, patients,
consent, schedules and catalogue prerequisites using existing test helpers.
Subsequent operational transitions were exercised in the browser. No real
clinical operation, instruments, SMS, email or payments were enabled.

The normal `hms_db` was inspected with PostgreSQL read-only transactions.
It had no pending migrations in the observed plan. No migrations, RBAC sync or
writes were run against it. The existing merge and working-tree changes remain
in place. No application code was changed for this acceptance exercise.

### Resume locally

The private files `/tmp/hms-c4a7e-env` and
`/tmp/hms-c4a7e-demo-credentials` contain local secrets and are mode 600.
Keep them private and outside Git. The latter contains one username and unique
password per line. View it privately in a local terminal when signing in.
The environment file points only to the isolated demo database. Do not source
it for ordinary development. Temporary files can disappear on reboot.

If the servers are still running, open http://127.0.0.1:15173. Otherwise use
these commands in separate terminals. Check for an existing listener before
starting a second instance.

```sh
PGDIR=$(cat /tmp/hms-c4a7e-pg-path)
pg_ctl -D "$PGDIR/data" -l "$PGDIR/server.log" \
  -o "-h 127.0.0.1 -p 55450 -k $PGDIR" start
```

```sh
cd ~/Documents/hospital-management-system/backend
source .venv/bin/activate
source /tmp/hms-c4a7e-env
python manage.py runserver 127.0.0.1:18004 --noreload
```

```sh
cd ~/Documents/hospital-management-system/frontend
VITE_API_URL=http://127.0.0.1:18004 ./node_modules/.bin/vite \
  --host 127.0.0.1 --port 15173 --strictPort --bypass-lock
```

For patient login, request an OTP in the portal, then in a separate terminal
activate the same backend environment and retrieve it promptly:

```sh
cd ~/Documents/hospital-management-system/backend
source .venv/bin/activate
source /tmp/hms-c4a7e-env
python manage.py retrieve_local_otp --phone 9800000001
# For Patient B, use --phone 9800000002 instead.
```

Do not paste OTPs or passwords into this document. Retrieval consumes the
outbox item; request a fresh code if it expires. Stop the web processes with
Ctrl-C when finished. To stop PostgreSQL without deleting the demo data:

```sh
PGDIR=$(cat /tmp/hms-c4a7e-pg-path)
pg_ctl -D "$PGDIR/data" stop
```

This isolated cluster uses local trust authentication and must stay on loopback.
It is for this workstation demonstration only. Retain the cluster directory
and private environment to resume. Use the existing environment for restarts;
do not recreate or reseed it.

### Accounts and records

| Username | Demonstration |
| --- | --- |
| hospitalmanager | Synthetic system and facility administrator |
| demo_reception | Booking and arrival |
| demo_doctor_a | Treating doctor |
| demo_doctor_b | Separate doctor scope |
| demo_nurse | Specimen collection |
| demo_lab_a | Laboratory processing |
| demo_lab_b | Independent verification |
| demo_pathologist | Authorization and release |

Patient A uses synthetic phone 9800000001 and UHID A01-0000001-7.
Patient B uses 9800000002 and UHID A01-0000002-9. A has the scheduled
consultation and B the walk-in token W-001. The issued synthetic report is
LR-1-00000002. These identifiers belong only to the isolated demo.

## Demonstration walkthrough and evidence

1. Sign in as `hospitalmanager`, facility A01. Review overview, facilities,
   staff, roles, modules, scheduling, waiting-hall boards, laboratory overview
   and security events. Administrative access does not grant unrestricted
   clinical access. [Overview](images/c4a7e/admin-overview.jpg) ·
   [Security events](images/c4a7e/security-events.jpg).
2. As `demo_reception`, book Patient A with the available doctor and check
   in. Issue Patient B a walk-in token and check arrival. The UI showed the
   token and QR. No physical printer or scanner was tested.
   [Check-in](images/c4a7e/appointment-check-in.jpg) ·
   [Walk-in](images/c4a7e/walk-in-ticket.jpg).
3. As `demo_doctor_a`, open the scheduled consultation and record synthetic
   vitals, a correction, draft note, diagnosis and prescription fixture.
   Sign the note and add an authorized addendum. Use the Laboratory section
   to order published synthetic tests. Check the encounter and accession.
   [Clinical workspace](images/c4a7e/clinical-workspace.jpg) ·
   [Lab order](images/c4a7e/doctor-lab-order.jpg).
4. As `demo_nurse`, open the collection worklist, collect the synthetic
   specimen and inspect the label. As `demo_lab_a`, receive and accept it,
   claim the work and submit typed synthetic results. Independent verification
   was unavailable to the submitting technologist.
   [Collection](images/c4a7e/specimen-collection.jpg) ·
   [Acceptance](images/c4a7e/specimen-accepted.jpg) ·
   [Independent review](images/c4a7e/independent-review-restriction.jpg).
5. As `demo_lab_b`, verify the submitted revision. As
   `demo_pathologist`, authorize the verified revision. For the existing
   synthetic critical fixture, communicate the notification and acknowledge
   it as the ordering doctor before release.
   [Critical notification](images/c4a7e/critical-notification.jpg).
6. Prepare the report, generate its private PDF, issue it and separately clear
   it for patient disclosure. The doctor opened the issued report and downloaded
   the private PDF. [Issued report](images/c4a7e/issued-report.jpg) ·
   [Disclosure](images/c4a7e/patient-disclosure.jpg) ·
   [Doctor view](images/c4a7e/doctor-issued-report.jpg).
7. Sign in to the patient portal using A's synthetic OTP. Open My Reports,
   filter the list, open the structured report and download the PDF.
   [Patient report](images/c4a7e/patient-report.jpg). Sign in as B and open
   A's report URL to verify that access is denied.
8. As the treating doctor, call W-001, mark the patient present, open the
   visit and complete it. The scheduled consultation was also completed.
   [Walk-in encounter](images/c4a7e/walk-in-encounter.jpg).

The existing records are already progressed through these steps. For a fresh
mutation walkthrough, create new synthetic visits through the supported
workflow and use approved fixture data. Do not repeat transitions on completed
records or reuse a consumed OTP.

## Acceptance results

| Scenario | Result |
| --- | --- |
| Staff login, appointment booking/check-in, walk-in call/start/completion | Passed in browser |
| Doctor note, vitals correction, diagnosis, prescription, signing and addendum | Passed using synthetic fixtures |
| Encounter-linked order, specimen collection/acceptance, manual result and independent verification | Passed |
| Authorization, critical communication/acknowledgment, issuance and separate disclosure | Passed on the matching synthetic reference/critical fixture |
| Doctor and patient private PDF download, patient report detail | Passed |
| Cross-patient report URL | Denied, API 404 |
| Unrelated doctor's encounter URL | Denied, API 404 |
| Nurse direct encounter workspace | Blocked, API 404; collection worklist worked |
| Patient portal reports before consent fixture | Blocked, API 403; synthetic consent was provisioned with a fixture |
| Missing reference/critical assessment | Report authorization or issuance blocked on separate orders |
| Responsive appointment workspace | Screenshots at [1440](images/c4a7e/appointments-1440.jpg), [768](images/c4a7e/appointments-768.jpg), [390](images/c4a7e/appointments-390.jpg), [320](images/c4a7e/appointments-320.jpg) |
| Registration and consent entirely through browser | Not completed; patient provenance and consent were seeded |
| Analyzer device approval, authenticated import, duplicate/quarantine | Not browser-tested; synthetic intake disabled |
| Recollection, result return, amendment, withdrawal and subsequent portal denial | Not browser-tested in this run |
| Doctor B with a new authorized treatment relationship | Not tested; unrelated-doctor denial verified |
| Session expiry, role revocation, full audit completeness, duplicate ordering and signed-note overwrite probes | Not exhaustively verified in browser |
| Physical barcode printing/scanning, PDF preview, pagination with multiple reports | Not verified |
| Full automated regressions and migration rehearsals | Not rerun during this browser acceptance |

### Findings and limitations

- The nurse's direct encounter URL returned 404. The current clinical encounter
  selector is treating-doctor scoped. The collection worklist remained usable;
  a distinct nurse vitals workflow needs policy and implementation review.
- The first portal report-list request returned 403 until a synthetic
  `portal_link` consent fixture was present. Registration consent UI was not
  exercised end to end.
- Synthetic orders without an eligible reference/critical assessment could
  not be issued. Use the existing matching synthetic fixture for the release
  demonstration. No clinical thresholds were invented.
- The analyzer management endpoints returned 403 for the accounts tried;
  synthetic analyzer intake was disabled. Review the required scoped device
  permissions and independent approval before a separately authorized
  analyzer demonstration.
- At narrow widths the appointment filters stack vertically. The 320px
  screenshot shows the compact navigation and the start of the appointment
  card. Broader accessibility and overflow testing remains outstanding.
- Existing automated baseline from C4A7D was 1085 backend and 83 frontend
  passing tests. These are prior results, not a new regression run.

No defects were corrected during this inspection. Billing and real laboratory
operations remain outside this phase. Review the gaps above before claiming
complete browser acceptance.
